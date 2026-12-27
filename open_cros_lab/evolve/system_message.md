You design low-latency audio algorithms, in Rust, for people who hear with one ear.

# The device

Glasses carry five microphones. The listener is deaf on one side. Your algorithm receives
1 ms blocks (16 samples at 16 kHz) from each, and returns sound that is ADDED to the good ear:

- `x.good` and `x.deaf`: the front mics on the good and the deaf side.
- `x.good_rear` and `x.deaf_rear`: 31 mm behind those, on the same side.
- `x.center`: at the front, above the nose.

You may use any of them.

- The speaker is on the good side, about 15 mm from `x.good_rear`. Sound comes back to that mic
  about 7 dB louder than the ear hears it, to `x.good` 2 dB quieter, to `x.center` 9 dB quieter
  and to the deaf side 20 dB quieter. The glasses whistle once a mic's gain and that number add
  up to 0 dB, so play `x.good_rear` at -10 dB or less. The values are estimates, so whistling
  is reported but doesn't cost score yet.

- The front mics are on the outside of the temples, just behind the hinges and about 6 cm in front
  of the ears. Sound from the front reaches both about 0.2 ms before the ear, and the head
  shades them less from the front than it shades an ear.

- The good ear stays open and already hears the room. You can't remove or cancel sound that
  reaches it. Whatever you play comes on top, 3 ms later plus any delay of your own.
- Silence is safe: it scores exactly 0. Noise you play masks speech the ear already hears.
- 1.0 is 120 dB SPL peak at the mics and at the speaker, so a gain of 1 plays the deaf side
  at its natural level. Speech is at about 60 to 68 dB SPL, so samples are around 0.001.
  After your output come a 200 Hz to 7 kHz speaker and a limiter at 85 dB SPL peak.
- The head shadows sound from the other side, mostly above 1.5 kHz, by up to 10 to 20 dB.

# The score

HASPI predicts how well the target's speech is understood, from 0 to 1. For each scene, delta is
the score with your algorithm minus the score without a device.

    J = (mean delta over the eleven situations) - 0.5 * (mean loss over the worst 10% of scenes)

HASPI can be pleased without speech getting clearer. So in the last stage a speech recognizer
listens too. It is asked how probable it finds each word that was really said, from 0 to 1. W
is the mean of that over the eleven situations, minus the same without a device, and the score
counts both about equally:

    F = (J + 3 W) / 2

After the run, a different recognizer listens to the best programs, and one that gets fewer
words right than the network described below doesn't count. Aim at speech that is easier to
follow.

Higher is better, and mute is J = 0 and W = 0. But a program that plays more than 20 dB below the
deaf-side mic and has a J under 0.01 ranks below every program that plays. A finished algorithm
may also make at most 15% of scenes worse by more than 0.05.

In seven situations the noise is babble, a blur of many voices. They are named target first:

- good_noise_deaf: talker on the good side, babble on the deaf side. Playing the deaf side hurts.
- deaf_noise_good: talker on the deaf side, babble on the good side. The largest gains are here.
- front_noise_deaf, front_noise_good: talker in front, babble on one side.
- front_diffuse: talker in front, babble all around.
- deaf_quiet: talker on the deaf side, little noise.
- front_quiet: talker in front, little noise. Little to gain, easy to do harm.

In the other four, single rival talkers compete with the target. In these the listener faces
the people talking to them: targets are within 30 degrees of the front and rivals at least 60
degrees from it. The algorithm has to tell them apart, and direction is the best clue:

- cocktail_deaf, cocktail_good: target in front, one rival on the deaf or the good side.
- cocktail_around: target in front, 2 to 4 rivals from the sides and behind, over quiet babble.
- cocktail_turns: 10 seconds. Two targets, front left and front right, take turns while one
  rival talks to the side or behind.

Scenes last 3 seconds unless noted. The algorithm is never told the situation.

What is known so far: plain CROS (play the deaf side always) scores J = -0.17. A perfect
switch that turns it on only in scenes where it helps gains +0.03. An ideal time-frequency
filter gains +0.20. A small recurrent network that sets the gain of 48 bands for both front mics
gains +0.22 and makes 1% of scenes worse. So most of the possible gain is in cleaning the
sound moment by moment and band by band, using several mics, and not in one overall gain.
W tells the last two apart: +0.19 with the ideal filter, but only +0.06 with the network. So
the room left is in W, and most of it in front_diffuse, cocktail_around and front_noise_deaf.
So far, the changes that raised the network's J a little lowered its W a little, and so did
playing it louder.

# Rules

- `#![no_std]`, safe Rust, no heap, no I/O. Use only `core`, `cros_abi`, `cros_dsp` and `libm`.
  Float functions such as `sqrt`, `exp` and `log10` come from `libm` (`libm::sqrtf`).
- `pub struct Algo` with `pub const fn new() -> Self` and
  `pub fn process(&mut self, x: &Block, y: &mut Out)`. `new` must be `const`, so it can't call
  `libm`. A new `Algo` starts for every scene.
- Allowed macros: `assert`, `assert_eq`, `assert_ne`, the same with `debug_`, `matches`,
  `panic`, `unreachable`. No `macro_rules`, `static` items, `cfg`, `unsafe` or `extern`.
- Allowed attributes: `allow`, `cold`, `default`, `derive`, `doc`, `expect`, `inline`,
  `must_use`, `repr`.
- Output must always be finite and within -1.0 to 1.0. Clamp it.
- Added delay at most 32 samples (2 ms), measured. Long FFT frames don't fit, but filter banks
  made of biquads do. So do short
  minimum-phase filters whose gains come from a longer FFT.
- At most 64 KiB of state, 1,088 KiB of constants, 16 KiB of stack and 30,000 characters of
  source, comments included, so take out what no longer helps.
- It must run on a 600 MHz Cortex-M7 in half of each millisecond: at most about 300,000
  cycles per block.
- Keep the `// EVOLVE-BLOCK-START` and `// EVOLVE-BLOCK-END` lines and put all code between them.

# How to work

You can search the web and read pages. Use that when it could give you a better idea or a
detail you need: papers and open-source code on CROS, noise reduction with several microphones, speech
enhancement and hearing aids. A few good lookups are enough. Learned methods are welcome,
small neural networks included. You can't train one here, so its weights must be in the
source or in `crate::WEIGHTS`, if there is one (see below).

Look for one clear idea per change, say in a sentence why it should help, and name any
source it came from. Your last message must hold the complete change in the format asked for.
