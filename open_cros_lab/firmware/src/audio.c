/* Five PDM microphones by DMA, and the speaker's I2S by interrupts. Both clocks are exact
 * parts of the same 76.8 MHz, so they never drift apart. */
#include <stdlib.h>
#include <string.h>
#include <zephyr/audio/dmic.h>
#include <zephyr/cache.h>
#include <zephyr/drivers/i2s.h>
#include <zephyr/drivers/pdm/pdm_alif.h>
#include <zephyr/kernel.h>

#include "audio.h"

static const struct device *const microphones = DEVICE_DT_GET(DT_ALIAS(microphones));
static const struct device *const speaker = DEVICE_DT_GET(DT_ALIAS(speaker));

/* For each place in `heard_t`, which of the samples from the driver. It gives the
 * channels that are on, in rising order. */
#ifdef CONFIG_KIT_FIVE_MICS
/* Pair 0 on the right, pair 1 on the left, pair 3 in the center. The front one of a pair
 * has its L/R pin at ground. */
#define CHANNELS (PDM_MASK_CHANNEL_0 | PDM_MASK_CHANNEL_1 | PDM_MASK_CHANNEL_2 |                   \
		  PDM_MASK_CHANNEL_3 | PDM_MASK_CHANNEL_6)
#define COUNT 5
#define PAIRS 3
static const uint8_t places[COUNT] = {0, 2, 1, 3, 4};
#else
/* The two on the board stand in for good and deaf. */
#define CHANNELS (PDM_MASK_CHANNEL_4 | PDM_MASK_CHANNEL_5)
#define COUNT 2
#define PAIRS 1
static const uint8_t places[COUNT] = {0, 1};
#endif

/* The driver first stores whole pairs, and then leaves out the channels that are off. */
#define HEARD_BYTES (BLOCK * PAIRS * 4)
#define HEARD_SIZE  (BLOCK * COUNT * 2)
K_MEM_SLAB_DEFINE_STATIC(heard_blocks, HEARD_BYTES, 4, 4);
K_MEM_SLAB_DEFINE_STATIC(played_blocks, sizeof(played_t), 4, 4);

/* When the next block is due, in clock cycles. */
static uint32_t due;
static bool first;
/* The blocks that `queue_silence` puts ahead of the sound. */
#define AHEAD CONFIG_KIT_BLOCKS_AHEAD

static void set_up_microphones(void)
{
	/* 16 kHz from a clock of 768 kHz. The IM72D128 has no mode for the 1.024 MHz of the
	 * other choice. */
	pdm_mode(microphones, PDM_MODE_HIGH_QUALITY_768_CLK_FRQ);

	/* Every channel gets the same settings, because the algorithm compares when sound
	 * arrives. Alif's examples have a filter for each channel that isn't flat, so this
	 * leaves the filter out. TODO on the kit: measure the response, and the gain. */
	for (int channel = 0; channel < 8; channel++) {
		if (CHANNELS & BIT(channel)) {
			struct pdm_ch_config config = {.ch_num = channel, .ch_iir_coef = 4};

			pdm_channel_config(microphones, &config);
			pdm_set_ch_phase(microphones, channel, 0);
			pdm_set_ch_gain(microphones, channel, 13);
		}
	}
	/* PDM_CTL1, "bypass FIR filter". The driver has no function for it. */
	mm_reg_t control = DT_REG_ADDR(DT_ALIAS(microphones)) + 4;

	sys_write32(sys_read32(control) | BIT(3), control);
}

static int queue_silence(void)
{
	static const played_t silence;

	return audio_write(&silence);
}

int audio_start(void)
{
	struct pcm_stream_cfg stream = {
		.pcm_width = 16,
		.pcm_rate = FS,
		.block_size = HEARD_BYTES,
		.mem_slab = &heard_blocks,
	};
	struct dmic_cfg in = {
		.streams = &stream,
		.channel = {.req_num_streams = 1, .req_num_chan = COUNT, .req_chan_map_lo = CHANNELS},
	};
	const struct i2s_config out = {
		.word_size = 24,
		.channels = 2,
		.format = I2S_FMT_DATA_FORMAT_I2S,
		.options = I2S_OPT_FRAME_CLK_MASTER | I2S_OPT_BIT_CLK_MASTER,
		.frame_clk_freq = FS,
		.block_size = sizeof(played_t),
		.mem_slab = &played_blocks,
		.timeout = 0,
	};
	int error;

	if (!device_is_ready(microphones) || !device_is_ready(speaker)) {
		return -ENODEV;
	}
	/* After a fault, both may still be running. */
	(void)dmic_trigger(microphones, DMIC_TRIGGER_STOP);
	(void)i2s_trigger(speaker, I2S_DIR_TX, I2S_TRIGGER_DROP);

	error = i2s_configure(speaker, I2S_DIR_TX, &out);
	if (error == 0) {
		error = dmic_configure(microphones, &in);
	}
	if (error == 0) {
		set_up_microphones();
		first = true;
		error = dmic_trigger(microphones, DMIC_TRIGGER_START);
	}
	return error;
}

int audio_read(heard_t *heard)
{
	const uint32_t block_cycles = sys_clock_hw_cycles_per_sec() / 1000;
	static int32_t least_late;
	static uint32_t blocks;
	void *samples;
	size_t size;

	/* The very first ones may take longer, while the microphones wake up. */
	if (dmic_read(microphones, 0, &samples, &size, first ? 100 : 3) != 0) {
		return -EIO;
	}
	if (size == HEARD_SIZE) {
		const int16_t(*in)[COUNT] = samples;

		memset(heard, 0, sizeof(*heard));
		for (int n = 0; n < BLOCK; n++) {
			for (int mic = 0; mic < COUNT; mic++) {
				(*heard)[n][mic] = in[n][places[mic]];
			}
		}
	}
	k_mem_slab_free(&heard_blocks, samples);
	if (size != HEARD_SIZE) {
		return -EIO;
	}

	if (first) {
		/* The speaker starts when the first block is in. It plays silence while this one is
		 * worked on, so the sound comes out that much later. */
		int error = 0;

		for (int i = 0; i < AHEAD && error == 0; i++) {
			error = queue_silence();
		}
		if (error == 0) {
			error = i2s_trigger(speaker, I2S_DIR_TX, I2S_TRIGGER_START);
		}
		due = k_cycle_get_32();
		first = false;
		blocks = 0;
		least_late = INT32_MAX;
		if (error != 0) {
			return error;
		}
	}
	/* The driver only logs it when samples get lost inside the chip. All later ones then
	 * come too late, though, because the processor's clock has the same source. A single
	 * block may be fetched late, while `kit_think` is busy, but never four in a row. */
	least_late = MIN(least_late, (int32_t)(k_cycle_get_32() - due));
	due += block_cycles;
	if (++blocks % 4 == 0) {
		if (abs(least_late) > (int32_t)block_cycles / 2) {
			return -EOVERFLOW;
		}
		least_late = INT32_MAX;
	}

#ifdef CONFIG_KIT_RECORD
	{
		static heard_t record[26000] Z_GENERIC_SECTION(SRAM1) __aligned(32);
		static size_t next;

		memcpy(record[next], heard, sizeof(*heard));
		sys_cache_data_flush_range(record[next], sizeof(*heard));
		next = (next + 1) % ARRAY_SIZE(record);
	}
#endif
	return 0;
}

int audio_write(const played_t *played)
{
	void *samples;

	if (k_mem_slab_alloc(&played_blocks, &samples, K_NO_WAIT) != 0) {
		return -ENOMEM;
	}
	memcpy(samples, played, sizeof(*played));
	int error = i2s_write(speaker, samples, sizeof(*played));

	if (error != 0) {
		k_mem_slab_free(&played_blocks, samples);
	}
	return error;
}

uint32_t audio_spare(void)
{
	/* `due` is already that of the next block, when the speaker needs this one. */
	int32_t spare = due + (AHEAD - 1) * (sys_clock_hw_cycles_per_sec() / 1000) - k_cycle_get_32();

	return MAX(spare, 0);
}
