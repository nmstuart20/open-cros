# Safety: before anything goes on an ear

The wearer may have only one working ear, so the device must not be able to harm it. These rules
apply to the glasses and to every algorithm, whatever its score in the simulator. The limits come
from the first plan, unchanged. The steps are adapted from the EarPod to the glasses' speaker.

**Status, December 24, 2026: nothing has been measured, so nothing may be worn yet.**

## Limits

| Limit | Value |
| --- | --- |
| Loudest peak with the limiter on | **85 dB SPL** |
| Loudest peak the hardware can make with the limiter bypassed | **90 dB SPL** |
| Delay from microphone to speaker | at most 5 ms, and 3 ms is the aim |

Peaks are unweighted. **Never raise these limits to get more loudness.**

## What the firmware must do

- Start muted, and unmute only when the wearer deliberately turns it on.
- Go back to mute after a crash, a reset, a power loss, a pulled cable or a lost audio block, and
  stay muted until it is turned on again.
- Restart from a watchdog if the audio stops being processed.
- Run the limiter and a hard cut-off last, **outside** the algorithm, so that no algorithm can
  get around them.
- Leave test tones and limiter bypasses out of the firmware that is worn.

The wearer also needs a mute switch that can be found without looking.

## Measuring loudness

Use the miniDSP EARS, with the calibration file for its serial number, the RAW version, and the
matching input gain. Record at 48 kHz without any processing, and check that nothing clips. The
glasses stay off the head.

1. **The hardware limit, 90 dB.** Play test signals after the limiter, with every gain at its
   highest. Start quietly. Use tones across the whole range, including 1 kHz and wherever the
   speaker is loudest, then noise and short bursts. If it is too loud, add fixed resistors in the
   speaker line and measure again.
2. **The limiter, 85 dB.** Use those results to choose the limiter's threshold, with a margin.
   Then drive it hard with tones, bursts and noise.
3. **Position.** Take the glasses off the fixture and put them back several times. The highest
   result counts. EARS is made for headphones, and a real ear can get a different level than the
   fixture, so keep the margin.

Keep the recordings, and note the firmware version, gains and resistors with them.

## Checks before the first wear

- [ ] Both loudness limits, measured as above
- [ ] Every fault mutes the output: start, reset, crash, pulled cable, low battery
- [ ] No whistling at the highest gain, also with a hand cupped over the speaker
- [ ] One hour without lost audio
- [ ] Delay measured
- [ ] Nothing that touches skin gets warm, and in the first version all batteries stay in the pouch
- [ ] A baseline for the hearing ear (below)

## Self-fit

There is no audiologist in this project. The wearer sets the volume, inside the limits above.

1. **Baseline first.** Test the right ear with the digits-in-noise test, over the same speaker at
   the same place and level. Repeat it every month, and after any session that leaves ringing or
   a feeling of fullness. If the result gets worse, stop listening through the device until it
   recovers.
2. Sit in a quiet room, with the glasses muted, and put them on.
3. Play a recorded voice at conversation level on the left. Raise the volume one small step at a
   time, for example 2 dB. Stop at the lowest step where the voice is clearly audible, and no
   louder than the same voice played on the right.
4. Play something loud on the left. If the peaks are uncomfortable, go back one step.
5. Write down the step, firmware, algorithm and date.

Stop at any discomfort, ringing, whistling or unexpected sound, and find the cause first.

**Measure and fit again** whenever the speaker, its resistors, a gain, the limiter or the shape of
the frame changes. After a change of algorithm, repeat the self-fit.

## Batteries

Don't pry, bend, heat or puncture a lithium battery. Don't reuse one that is bent or swollen. A
battery built into the frame needs protection against overcharge, short circuit and heat, checked
off the head.

## Tools that don't exist yet

The digits-in-noise test and the scripts that turn EARS recordings into sound levels aren't
written. [Prompts 3, 4, 5 and 9 of the first plan](archive/PLAN.md) describe them.

## Other people

These rules are for the builder's own use. Before anyone else wears the glasses, read phases 5
and 6 of [the first plan](archive/PLAN.md). Ask people before recording them.
