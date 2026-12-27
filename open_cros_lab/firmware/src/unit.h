#pragma once
#include <stdbool.h>
#include <stdint.h>

/* Runs one step whose result is known, several times. Gives the longest time in
 * nanoseconds and the largest difference, or an error. */
int unit_check(uint32_t *ns, int *difference);

/* For crates/cros-kit. */
extern const float unit_feature_step;
bool unit_start(const int16_t *features);
bool unit_finish(int16_t *gains);
