/* The headphone chip WM8904 on the kit, for I2S at 16 kHz with the chip as a follower. It
 * gets no clock of its own, so it makes one from the I2S bit clock. That has to run
 * already. Register numbers are from the chip's datasheet, and the order in which the
 * output is turned on avoids pops. */
#include <zephyr/drivers/i2c.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/byteorder.h>

#include "audio.h"

static const struct i2c_dt_spec chip = I2C_DT_SPEC_GET(DT_NODELABEL(codec));

#define RESET         0x00 /* reads as 0x8904 */
#define BIAS          0x04
#define VMID          0x05
#define POWER_OUTPUTS 0x0E
#define POWER_DACS    0x12
#define CLOCK_RATES_1 0x15
#define CLOCK_RATES_2 0x16
#define INTERFACE_1   0x19
#define DAC_DIGITAL_1 0x21
#define OUT_LEFT      0x39
#define OUT_RIGHT     0x3A
#define SERVO_ENABLE  0x43
#define SERVO_START   0x44
#define SERVO_STATE   0x4D
#define HEADPHONES    0x5A
#define CHARGE_PUMP   0x62
#define CLASS_W       0x68
#define FLL_1         0x74
#define FLL_2         0x75
#define FLL_3         0x76
#define FLL_4         0x77
#define FLL_5         0x78
#define INTERRUPTS    0x7F

/* -12 dB. `LOUDEST_PA` in crates/cros-kit counts on it, so never raise it alone. */
#define VOLUME 0x2D
#define MUTE   BIT(8)
/* Both sides change at once. */
#define UPDATE BIT(7)

static int write(uint8_t reg, uint16_t value)
{
	uint8_t bytes[] = {reg, value >> 8, value & 0xFF};

	return i2c_write_dt(&chip, bytes, sizeof(bytes));
}

static int read(uint8_t reg, uint16_t *value)
{
	uint8_t bytes[2];
	int error = i2c_write_read_dt(&chip, &reg, 1, bytes, sizeof(bytes));

	*value = sys_get_be16(bytes);
	return error;
}

/* Waits until all of `bits` are set. */
static int wait_for(uint8_t reg, uint16_t bits, int ms)
{
	uint16_t value;

	for (; ms > 0; ms--) {
		if (read(reg, &value) == 0 && (value & bits) == bits) {
			return 0;
		}
		k_msleep(1);
	}
	return -ETIMEDOUT;
}

struct step {
	uint8_t reg;
	uint16_t value;
	uint16_t then_ms;
};

static int write_all(const struct step *steps, size_t count)
{
	for (size_t i = 0; i < count; i++) {
		int error = write(steps[i].reg, steps[i].value);

		if (error != 0) {
			return error;
		}
		if (steps[i].then_ms != 0) {
			k_msleep(steps[i].then_ms);
		}
	}
	return 0;
}

int codec_start(void)
{
	static const struct step clocks[] = {
		{RESET, 0, 5},
		/* Bias and the middle voltage, first fast and then precise. */
		{BIAS, 0x0019, 0},
		{VMID, 0x0007, 5},
		{VMID, 0x0003, 0},
		/* From 1.024 MHz: times 96, and then by 24, is 4.096 MHz, or 256 x 16 kHz. */
		{CLOCK_RATES_2, 0, 0},
		{FLL_1, 0, 0},
		{FLL_2, 23 << 8, 0},
		{FLL_3, 0, 0},
		{FLL_4, 96 << 5, 0},
		{FLL_5, 2, 0},
		{FLL_1, BIT(1), 1},
		{FLL_1, BIT(1) | BIT(0), 0},
	};
	static const struct step sound[] = {
		{CLOCK_RATES_1, 3 << 10 | 2, 0},
		{CLOCK_RATES_2, BIT(14) | BIT(2) | BIT(1), 0},
		/* 24 bits, I2S. */
		{INTERFACE_1, 2 << 2 | 2, 0},
		{DAC_DIGITAL_1, BIT(3), 0},
		{OUT_LEFT, MUTE | VOLUME, 0},
		{OUT_RIGHT, MUTE | UPDATE | VOLUME, 0},
		{CHARGE_PUMP, BIT(0), 0},
		{CLASS_W, BIT(2) | BIT(0), 5},
		{POWER_DACS, BIT(3) | BIT(2), 0},
		{POWER_OUTPUTS, BIT(1) | BIT(0), 0},
		{HEADPHONES, 0x11, 1},
		{HEADPHONES, 0x33, 0},
		/* Measures away the constant voltage. */
		{SERVO_ENABLE, 0x03, 0},
		{SERVO_START, 0x30, 0},
	};
	uint16_t id;
	int error = read(RESET, &id);

	if (error == 0 && id != 0x8904) {
		error = -ENODEV;
	}
	if (error == 0) {
		error = write_all(clocks, ARRAY_SIZE(clocks));
	}
	if (error == 0) {
		error = wait_for(INTERRUPTS, BIT(2), 100);
	}
	if (error == 0) {
		error = write_all(sound, ARRAY_SIZE(sound));
	}
	if (error == 0) {
		error = wait_for(SERVO_STATE, 0x0300, 500);
	}
	if (error == 0) {
		/* The output stage, and then its connection. */
		error = write(HEADPHONES, 0x77);
	}
	if (error == 0) {
		error = write(HEADPHONES, 0xFF);
	}
	return error;
}

int codec_mute(bool mute)
{
	uint16_t volume = (mute ? MUTE : 0) | VOLUME;
	/* Tries all of them, even if one fails. */
	int errors[] = {
		write(DAC_DIGITAL_1, mute ? BIT(3) : 0),
		write(OUT_LEFT, volume),
		write(OUT_RIGHT, UPDATE | volume),
	};

	return errors[0] != 0 || errors[1] != 0 || errors[2] != 0 ? -EIO : 0;
}
