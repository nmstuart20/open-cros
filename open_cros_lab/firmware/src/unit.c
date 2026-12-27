/* One step of B8's network on the neural unit, without TensorFlow: Vela's commands go
 * straight to Arm's driver. python/npu.py writes the files. */
#include <ethosu_driver.h>
#include <stdlib.h>
#include <string.h>
#include <zephyr/kernel.h>

#include "step.h"
#include "unit.h"

/* The unit reads all of these itself. */
#define FILE_IN_FLASH(name, file)                                                                  \
	__asm__(".pushsection .rodata." #name ", \"a\"\n.balign 16\n.global " #name "\n" #name     \
		":\n.incbin \"" STEP "/" file "\"\n.global " #name "_end\n" #name                  \
		"_end:\n.popsection\n");                                                           \
	extern const uint8_t name[], name##_end[]

FILE_IN_FLASH(step_commands, "commands.bin");
FILE_IN_FLASH(step_weights, "weights.bin");
FILE_IN_FLASH(step_check, "check.bin");

const float unit_feature_step = STEP_FEATURE_STEP;

/* In the tightly coupled memory, which has no cache that could be out of date. */
static uint8_t arena[STEP_ARENA_BYTES] __aligned(16);
static struct ethosu_driver *driver;

static int invoke(void)
{
	uint64_t bases[] = {(uintptr_t)step_weights, (uintptr_t)arena};
	const size_t sizes[] = {step_weights_end - step_weights, sizeof(arena)};

	if (driver == NULL) {
		driver = ethosu_reserve_driver();
	}
	return ethosu_invoke_async(driver, step_commands, step_commands_end - step_commands, bases,
				   sizes, ARRAY_SIZE(bases), NULL);
}

bool unit_start(const int16_t *features)
{
	memcpy(arena + STEP_FEATURES_AT, features, STEP_FEATURES_BYTES);
	return invoke() == 0;
}

bool unit_finish(int16_t *gains)
{
	/* 1 means that it is still busy, which is as bad as an error: the filters can't
	 * wait. Then let it end, so that the next step can start. */
	int result = ethosu_wait(driver, false);

	if (result == 1) {
		(void)ethosu_wait(driver, true);
	}
	if (result != 0) {
		return false;
	}
	memcpy(gains, arena + STEP_GAINS_AT, STEP_GAINS_BYTES);
	memmove(arena + STEP_MEMORY_AT, arena + STEP_NEW_MEMORY_AT, STEP_MEMORY_BYTES);
	return true;
}

static int largest_difference(const void *one, const void *other, size_t bytes)
{
	const int16_t *a = one, *b = other;
	int largest = 0;

	for (size_t i = 0; i < bytes / 2; i++) {
		largest = MAX(largest, abs(a[i] - b[i]));
	}
	return largest;
}

int unit_check(uint32_t *ns, int *difference)
{
	const uint8_t *in = step_check;
	const uint8_t *out = in + STEP_FEATURES_BYTES + STEP_MEMORY_BYTES;

	*ns = 0;
	*difference = 0;
	for (int i = 0; i < 10; i++) {
		memcpy(arena + STEP_FEATURES_AT, in, STEP_FEATURES_BYTES);
		memcpy(arena + STEP_MEMORY_AT, in + STEP_FEATURES_BYTES, STEP_MEMORY_BYTES);
		uint32_t start = k_cycle_get_32();

		if (invoke() != 0 || ethosu_wait(driver, true) != 0) {
			return -EIO;
		}
		*ns = MAX(*ns, k_cyc_to_ns_floor32(k_cycle_get_32() - start));
		*difference = MAX(*difference, largest_difference(arena + STEP_GAINS_AT, out,
								  STEP_GAINS_BYTES));
		*difference = MAX(*difference,
				  largest_difference(arena + STEP_NEW_MEMORY_AT,
						     out + STEP_GAINS_BYTES, STEP_MEMORY_BYTES));
	}
	memset(arena, 0, sizeof(arena));
	return 0;
}
