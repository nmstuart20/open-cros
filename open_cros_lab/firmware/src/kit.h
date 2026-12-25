/* What crates/cros-kit offers. Only the thread that handles sound may call these. */
#pragma once
#include <stdbool.h>
#include <stdint.h>

#define BLOCK 16
#define MICS  5
#define FS    16000

/* One millisecond, in the order good, deaf, good_rear, deaf_rear, center. */
typedef int16_t heard_t[BLOCK][MICS];
/* 24 bits, left and right. */
typedef int32_t played_t[BLOCK][2];

void kit_prepare(void);
/* Both are false if something failed, and then it is silent already. `kit_think` comes after
 * every `kit_play`, once the sound is on its way. It may take longer than a millisecond,
 * but not on average. */
bool kit_play(const heard_t *heard, played_t *played);
bool kit_think(void);
void kit_press(void);
void kit_fault(void);
bool kit_is_on(void);
/* In dB SPL, since the last call. */
void kit_levels(float levels[MICS]);
