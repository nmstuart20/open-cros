/* Sound in and out. `audio.c` has the kit's, and `audio_emulated.c` files. */
#pragma once
#include "kit.h"

/* Starts both, or starts them again. The speaker gets silence at first. */
int audio_start(void);
/* Waits for the next millisecond. Fails if some was lost. */
int audio_read(heard_t *heard);
int audio_write(const played_t *played);
/* How long before the speaker would have run out the last one came, in clock cycles. */
uint32_t audio_spare(void);

/* The chip behind the headphone jack. It needs the clock of the running sound. */
int codec_start(void);
int codec_mute(bool mute);
