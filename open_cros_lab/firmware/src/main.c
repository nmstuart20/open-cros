/* The kit's program: sound in, through crates/cros-kit, and out again, every millisecond.
 * It starts silent. Pressing the joystick turns the sound on or off. After any fault it
 * is silent until the next press (docs/safety.md). */
#include <math.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/watchdog.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/reboot.h>

#include "audio.h"
#ifdef CONFIG_KIT_EMULATED
#include <zephyr/arch/common/semihost.h>
#elif defined(CONFIG_KIT_B8)
#include "unit.h"
#endif

/* B8 takes a different share of its work in each of four blocks. */
#define PHASES 4

static atomic_t pressed, on, blocks, lost, failed;
static atomic_t codec_failed;

/* Filled by the sound thread once a second, and then printed by the other. */
static struct {
	uint32_t play_ns, think_ns[PHASES], spare_ns;
	float levels[MICS];
} report;
K_SEM_DEFINE(report_ready, 0, 1);

/* Called from Rust. */
FUNC_NORETURN void kit_panic(void)
{
	sys_reboot(SYS_REBOOT_COLD);
	CODE_UNREACHABLE;
}

/* Without this, a crash would stop everything but the sound chip, and wait there. */
void k_sys_fatal_error_handler(unsigned int reason, const struct arch_esf *esf)
{
	printk("crash: reason %u in %s\n", reason, k_thread_name_get(k_current_get()));
	kit_panic();
}

/* Cycles since the block started that the kit wouldn't need. */
static uint32_t left_out;

void kit_leave_out(bool running)
{
	left_out += running ? -k_cycle_get_32() : k_cycle_get_32();
}

static void measure(uint32_t play, uint32_t think, uint32_t spare)
{
	static uint32_t longest_play, longest_think[PHASES], least_spare = UINT32_MAX;
	static uint32_t count;
	uint32_t phase = count++ % PHASES;

	longest_play = MAX(longest_play, play);
	longest_think[phase] = MAX(longest_think[phase], think);
	least_spare = MIN(least_spare, spare);
	if (count % 1000 == 0 && k_sem_count_get(&report_ready) == 0) {
		report.play_ns = k_cyc_to_ns_floor32(longest_play);
		report.spare_ns = k_cyc_to_ns_floor32(least_spare);
		for (int i = 0; i < PHASES; i++) {
			report.think_ns[i] = k_cyc_to_ns_floor32(longest_think[i]);
			longest_think[i] = 0;
		}
		longest_play = 0;
		least_spare = UINT32_MAX;
		kit_levels(report.levels);
		k_sem_give(&report_ready);
	}
}

static void handle_sound(void *a, void *b, void *c)
{
	static heard_t heard;
	static played_t played;

	kit_prepare();
	for (;;) {
		int error = audio_start();

		while (error == 0 && audio_read(&heard) == 0) {
			uint32_t start = k_cycle_get_32();

			if (atomic_clear(&pressed)) {
				kit_press();
			}
			if (atomic_get(&codec_failed)) {
				kit_fault();
			}
			if (!kit_play(&heard, &played)) {
				atomic_inc(&failed);
			}
			uint32_t play = k_cycle_get_32() - start;

			error = audio_write(&played);
			uint32_t spare = audio_spare();

			start = k_cycle_get_32();
			if (!kit_think()) {
				atomic_inc(&failed);
			}
			measure(play, k_cycle_get_32() - start - left_out, spare);
			left_out = 0;
			atomic_set(&on, kit_is_on());
			atomic_inc(&blocks);
		}
		kit_fault();
		atomic_set(&on, false);
		atomic_inc(&lost);
#ifdef CONFIG_KIT_EMULATED
		/* The end of the file. */
		k_sleep(K_FOREVER);
#endif
		k_msleep(10);
	}
}
/* Ahead of everything but interrupts. */
K_THREAD_DEFINE(sound, 32768, handle_sound, NULL, NULL, NULL, K_PRIO_COOP(0), 0, SYS_FOREVER_MS);

static void print_report(void)
{
	printk("%s | play %u think", atomic_get(&on) ? "on " : "off", report.play_ns / 1000);
	for (int i = 0; i < PHASES; i++) {
		printk(" %u", report.think_ns[i] / 1000);
	}
	printk(" spare %u us | microphones", report.spare_ns / 1000);
	for (int mic = 0; mic < MICS; mic++) {
		printk(" %d", (int)lroundf(report.levels[mic]));
	}
	size_t unused = 0;

	(void)k_thread_stack_space_get(sound, &unused);
	printk(" dB | lost %ld, failed %ld | stack %u free\n", atomic_get(&lost),
	       atomic_get(&failed), (unsigned int)unused);
}

#ifdef CONFIG_KIT_EMULATED
int main(void)
{
	atomic_set(&pressed, true);
	k_thread_start(sound);
	while (atomic_get(&lost) == 0) {
		if (k_sem_take(&report_ready, K_MSEC(1)) == 0) {
			print_report();
		}
	}
	printk("played %ld ms, failed %ld\n", atomic_get(&blocks), atomic_get(&failed));
	/* SYS_EXIT with "the application is done". */
	semihost_exec(0x18, (void *)0x20026);
	return 0;
}
#else
static const struct gpio_dt_spec button = GPIO_DT_SPEC_GET(DT_ALIAS(sw0), gpios);
static const struct device *const watchdog = DEVICE_DT_GET(DT_ALIAS(watchdog0));

/* True once for each time the button goes down. */
static bool button_went_down(void)
{
	/* So a button that is held at the start doesn't count. */
	static bool was_down = true;
	static int same;
	bool down = gpio_pin_get_dt(&button) == 1;

	/* It has to stay for 30 ms, because contacts bounce. */
	same = down == was_down ? 0 : same + 1;
	if (same < 3) {
		return false;
	}
	was_down = down;
	same = 0;
	return down;
}

/* The first time it runs out, it only calls this. The second time, it resets by itself. */
static void restart(const struct device *device, int channel)
{
	kit_panic();
}

static int start_watchdog(void)
{
	const struct wdt_timeout_cfg timeout = {
		.window = {.max = 500},
		.callback = restart,
		.flags = WDT_FLAG_RESET_SOC,
	};
	int error = wdt_install_timeout(watchdog, &timeout);

	return error < 0 ? error : wdt_setup(watchdog, 0);
}

int main(void)
{
	int error;

	printk("\nNothing here has been measured yet. Don't wear it (docs/safety.md).\n");
#ifdef CONFIG_KIT_B8
	uint32_t ns;
	int difference;

	if (unit_check(&ns, &difference) == 0) {
		printk("neural unit: %u us a step, largest difference %d of 32767\n", ns / 1000,
		       difference);
	} else {
		printk("neural unit: failed\n");
	}
#endif
	error = gpio_pin_configure_dt(&button, GPIO_INPUT);
	if (error != 0) {
		printk("button: error %d, so it stays silent\n", error);
	}
	error = start_watchdog();
	if (error != 0) {
		printk("watchdog: error %d, so it stays silent\n", error);
		atomic_set(&codec_failed, true);
	}
	k_thread_start(sound);

	bool codec_ready = false, codec_on = false;
	long fed = 0;

	for (;;) {
		k_msleep(10);
		long now = atomic_get(&blocks);

		/* Only while sound goes on. Otherwise it restarts everything. */
		if (now != fed) {
			fed = now;
			(void)wdt_feed(watchdog, 0);
		}
		if (!codec_ready && !atomic_get(&codec_failed) && now > 100) {
			error = codec_start();
			codec_ready = error == 0;
			if (error != 0) {
				printk("headphone chip: error %d, so it stays silent\n", error);
				atomic_set(&codec_failed, true);
			}
		}
		if (button_went_down() && codec_ready) {
			atomic_set(&pressed, true);
		}
		/* Off in two places: the numbers are zero, and the headphone chip is muted. */
		bool want = atomic_get(&on);

		if (codec_ready && want != codec_on) {
			if (codec_mute(!want) == 0) {
				codec_on = want;
			} else {
				atomic_set(&codec_failed, true);
			}
		}
		if (k_sem_take(&report_ready, K_NO_WAIT) == 0) {
			print_report();
		}
	}
	return 0;
}
#endif
