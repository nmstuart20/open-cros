/* In QEMU: from `in.raw`, and to `out.raw`, as in crates/cros-kit/examples/play.rs. */
#include <zephyr/arch/common/semihost.h>
#include <zephyr/kernel.h>

#include "audio.h"

static long in, out;

int audio_start(void)
{
	in = semihost_open("in.raw", SEMIHOST_OPEN_RB);
	out = semihost_open("out.raw", SEMIHOST_OPEN_WB);
	return in < 0 || out < 0 ? -ENOENT : 0;
}

int audio_read(heard_t *heard)
{
	/* Files never keep it waiting, but the rest of the program needs a turn too. */
	k_sleep(K_TICKS(1));
	return semihost_read(in, heard, sizeof(*heard)) == sizeof(*heard) ? 0 : -ENODATA;
}

int audio_write(const played_t *played)
{
	return semihost_write(out, played, sizeof(*played));
}

/* Files wait. */
uint32_t audio_spare(void)
{
	return 0;
}

int codec_start(void)
{
	return 0;
}

int codec_mute(bool mute)
{
	return 0;
}
