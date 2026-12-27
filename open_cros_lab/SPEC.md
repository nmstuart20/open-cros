# open-cros-sim: specification

Status: 2026-12-25. M0 to M5d, M5f and M5g are built, and B8, which hears five microphones, is the best algorithm so far (§8). Whether it runs on the glasses has not been measured (§6.4), and neither has the feedback path of the glasses (§5.4).

**Target device since 2026-12-24:** the glasses in [GLASSES.md](../GLASSES.md), with five microphones, an open-ear speaker and an Alif E8 kit, later an E4. Earlier parts of this project aimed at the Brilliant Labs Halo and a Teensy 4.1. Dated results below are left as they were.

An offline acoustic simulator and scoring harness for one-ear hearing. It scores small Rust audio algorithms, and OpenEvolve uses that score to search for better ones.

Items marked **[CHECKED]** were tested against the real packages while writing this spec (Appendix A). Items marked **[ASSUMED]** are starting values that need a measurement.

---

## 1. Goal

A person with single-sided deafness wears glasses with microphones on both sides. Our glasses will have five (§5.1). The device plays sound to the hearing ear. Find an algorithm that decides, moment to moment, what to add to that ear.

**Success:** on held-out scenes, an evolved algorithm

1. beats the tuned hand-written baseline (B4, §8), with a paired bootstrap 95% confidence interval above zero, and
2. harms at most 15% of scenes (§7.4), and
3. fits the target chip and latency budget.

**Since B8:** on `screen` and `rank`, B6 beat B4, B7 beat B6 and B8 beats B7, the last two by words too (§8). A new algorithm now has to beat B8, or B7 if it hears only two microphones. `words.py` still compares with B6 (§7.5). `validation` hasn't been used yet.

### Non-goals for v1

- Real-time simulation
- Movement and obstacles in the fitness score. They are planned as report-only scenes (§4.7)
- Acoustic feedback from speaker to mic in the fitness score. It has its own check (§5.4)
- Simulating the chip's neural units. Candidates are Rust for the main processor, networks included (§9.6). `npu.py` converts a finished network for them (§6.5)
- Restoring sound localization
- Any medical claim

### Two facts that shape the design

- **The good ear stays open.** Room sound reaches it whatever the device does. The device can only *add* sound, so every score is computed on open-ear sound plus device output.
- **Silence is a safe answer.** A muted device is never worse than wearing nothing. Fitness must reward benefit, or evolution will find mute.

---

## 2. Design rules

1. **Use existing tools first.** Write new code only where no package fits.
2. **Rust for** the candidate algorithms, scene schema, mixer, runner, safety gates, fitness and CLI.
3. **Python for** Pyroomacoustics, HASPI and STOI scoring, network training (§9.6), and the OpenEvolve adapter.
4. **Join them with files and subprocesses,** not PyO3. Float32 WAV for audio, JSON for metadata.
5. **Same inputs, same score.** Every random draw takes an explicit seed.
6. **Render once, evaluate many times.** Room simulation never runs inside the evolution loop.
7. **Treat every candidate as hostile.** Evolution will exploit any gap in the scorer.

---

## 3. Architecture

```
scenes/*.toml
     |
     v
[crosim gen]  Rust: expand templates into seeded scene manifests
     |
     v
[render.py]   Python: Pyroomacoustics + head responses -> cached stems
     |
     v
cache/<scene_hash>/{target,noise}_{ear_good,mic_*}.wav, ref.wav
     |
     |        candidate.rs  <---- OpenEvolve <---- Claude / Codex / Gemini
     |             |                   ^
     v             v                   |
[crosim run]  Rust: gates, build, stream blocks, add open ear
     |                                 |
     v                                 |
[score.py]    Python: STOI screen, HASPI   ----> metrics + feedback
```

Rendering is linear, so target and noise are stored as separate stems. SNR is applied at mix time without rendering again.

### Repository layout

```
open-cros-sim/
  Cargo.toml                 # workspace
  crates/
    cros-abi/                # no_std: Block, Ctx, constants
    cros-dsp/                # no_std: reviewed FFT, biquad, envelope helpers
    cros-candidate/          # shim that compiles one candidate file
    cros-kit/                # no_std: all that the kit does with sound (§6.6)
    crosim/                  # CLI: gen, gate, run, fitness, report
  python/
    render.py  score.py  evaluator.py  tune.py
    network.py  train.py       # B6, B7 and B8 (§9.6)
    npu.py                     # B8's network for the chip's neural units (§6.5)
    feedback.py                # the path from the speaker to the microphones (§5.4)
    speech_features.py         # part of B7's training goal (§9.6)
    confidence.py              # the word measure in the last stage (§7.5)
    recognize.py  words.py     # a second opinion on the scores (§7.5)
    pyproject.toml           # exact version pins + lock file
  candidates/                # baselines, also used as evolution seeds
  scenes/                    # dev templates only
  evolve/config.yaml
  firmware/                  # the program for the Alif kit (§6.6)
  DATA_LICENSES.md
```

The holdout set does **not** live in this repository (§10.3).

---

## 4. Scenes

### 4.1 Template format

```toml
schema = 1
name = "restaurant-small"
seed = 1001
count = 32
duration_s = 3.0
sample_rate = 16000

[listener]
deaf_side = "left"           # generator can mirror scenes
position_m = [3.0, 2.5, 1.2]

[room]
size_m = { min = [4.0, 3.5, 2.5], max = [9.0, 7.0, 3.5] }
rt60_s = [0.25, 0.8]

[target]
stratum = "front_noise_deaf"
azimuth_deg = [-30.0, 30.0]  # 0 = front, positive = left
distance_m = [0.8, 2.0]
level_db_spl = [60.0, 68.0]

[[noise]]
kind = "babble"
azimuth_deg = [60.0, 120.0]
distance_m = [1.0, 3.0]

[mix]
snr_db = [-6.0, 9.0]         # defined at head center, before head shadow
```

`crosim gen` turns this into fully resolved JSON manifests. The scene hash covers the manifest, source audio hashes, head-response file hash, and renderer version.

### 4.2 Strata

Results are always reported per stratum. An average alone can hide harm.

| Stratum | Target | Noise | What it tests |
|---|---|---|---|
| `good_noise_deaf` | good side | deaf side | CROS can hurt here |
| `deaf_noise_good` | deaf side | good side | CROS should help most |
| `front_noise_deaf` | front | deaf side | common conversation |
| `front_noise_good` | front | good side | deaf-side mic is cleaner |
| `front_diffuse` | front | all around | realistic restaurant |
| `deaf_quiet` | deaf side | very low | basic CROS benefit |
| `front_quiet` | front | very low | device should do no harm |

Four more strata have single rival talkers instead of babble: see §4.6.

### 4.3 Which talker is the target?

The algorithm is never told. In the seven strata above, the scored target is a single talker and the noise is babble, so the two can be told apart. With rival talkers, see §4.6.

**Swap test (report only).** Two single talkers, one per side, scored twice with the target label swapped. The audio is identical, so no audio-only algorithm can win both. This shows how an algorithm guesses. It is excluded from fitness.

### 4.4 Data splits

| Split | Scenes | Used for | Visible to evolution? |
|---|---|---|---|
| `train` | mixed while training | training networks, never a score | no, only the finished weights |
| `screen` | 99 | Stage 1 | score + mean per stratum |
| `select` | 77 | Stage 2 | score + feedback |
| `rank` | 396 | Stage 3 | score + feedback |
| `validation` | 512 | promotion decisions, by hand | no |
| `holdout` | 1,000 | once per release | no |

Splits must not share talkers, noise recordings or rooms. A different seed alone is not enough.

### 4.5 Source audio

Record the source, license and hash for every file in `DATA_LICENSES.md`, and review each license before adding data. Candidate sources are LibriSpeech for speech, and MUSAN or DEMAND for noise. Avoid non-commercial data in the core set if the glasses may ever be sold.

### 4.6 Cocktail-party scenes

**Goal:** scenes that push algorithms toward following one voice among several. This is a main aim of the project, for the simulator and eventually the device, so these scenes come before the long evolution run. Babble is a blur of voices, so an algorithm can treat it as noise. A few distinct voices are harder, because the unwanted sound is speech too.

| Stratum | Target | Competing sound | What it tests |
|---|---|---|---|
| `cocktail_deaf` | front | one talker, deaf side | not sending the wrong voice to the good ear |
| `cocktail_good` | front | one talker, good side | finding the target on the deaf-side mic |
| `cocktail_around` | front | 2 to 4 talkers all around, over quiet babble | a busy table |
| `cocktail_turns` | two partners in front, left and right, taking turns | one talker to the side or behind | following a conversation as it moves |

**Who is the target?** Whoever is talking to the listener. Each scene knows that, and it is what gets scored. An algorithm has to work it out, and may use any clue it can get:

- **Direction, available now.** In these scenes the listener faces the conversation: people talking to them are within 30° of the front, and rivals are at least 60° from it. This rule is public. `crosim gen` refuses a template that breaks it.
- **Sensors, from M5e.** A compass and accelerometer say how the head turns, which only helps once scenes move. The glasses in GLASSES.md have neither yet (§13 question 4).
- **Context, later.** A model could judge from what is said, and from who answers whom, whether somebody is talking to the listener (§13 question 6). These scenes can't test that: LibriSpeech is people reading books aloud. It needs recordings of real conversations, and scenes where the person in front is not the one who matters.

**Scene details**

- Rivals are a separate `rival` kind of recording: one talker at a time, never a target, and following the split rules in §4.4. In a scene no two are the same person. They are also the voices in the babble.
- `mix.snr_db` is the target against **each** rival, from 6 dB louder to 6 dB quieter. The manifest also holds the level against all of them together. Babble in `cocktail_around` is 10 dB below each rival.
- Each voice's median pitch is measured from its recordings. Scenes where a target and a rival are under 4 semitones apart count as similar voices and are reported separately.
- `cocktail_turns` lasts 10 s and has three turns of 2.4 to 4.1 s with 0.2 s between them. Either partner may start. Turns are cut from read speech, so they can begin or end in the middle of a word.

**Limits to expect**

- The good ear is open, so the device can't remove a competing voice that reaches it directly. It can only add a cleaner copy of the target.
- With two microphones, separating more than one competing talker by direction alone is hard.
- HASPI measures how well the target's sound survives. It doesn't measure the confusion of hearing two understandable voices, so listening tests matter more here.

**Scoring: in fitness since 2026-12-23.** The rule was to move these strata into `J` only if O2 is at least 0.05 above the best baseline on them. They passed easily. Mean delta over no device, on 128 `screen` and 256 `rank` scenes, which have 4 and 12 target voices:

| Stratum | B2 | B5 | O2 | B2 on `rank` | B5 on `rank` | O2 on `rank` |
|---|---|---|---|---|---|---|
| `cocktail_deaf` | -0.068 | -0.049 | +0.218 | -0.061 | -0.052 | +0.196 |
| `cocktail_good` | -0.010 | +0.003 | +0.237 | +0.027 | +0.020 | +0.242 |
| `cocktail_around` | +0.003 | +0.006 | +0.152 | +0.011 | +0.008 | +0.219 |
| `cocktail_turns` | -0.066 | -0.063 | +0.238 | -0.082 | -0.080 | +0.203 |

- No real baseline helps by more than 0.03 anywhere, and plain CROS harms about 30% of scenes. B4 stays silent.
- **O2 is a looser ceiling here than with babble.** It is told which voice is the target. A real algorithm must work that out, so expect less of this gain to be reachable.
- Similar voices matter little to these baselines and only slightly to O2 (+0.203, against +0.226 for different voices), because none of them tells voices apart by pitch. They may matter more to algorithms that do.

From here on, change `J` only between evolution campaigns.

### 4.7 Moving scenes and obstacles (planned for M5e)

**Goal:** scenes closer to real life, where the listener walks and turns their head, talkers move, and things get in the way. §5.3 covers how they are rendered.

Added in this order, each one working before the next starts:

| Step | What moves or changes | What it tests |
|---|---|---|
| 1. Head turns | the listener turns toward a talker | the good and deaf sides trading places mid-sentence |
| 2. Walking | the listener, then talkers | steady changes in level and delay |
| 3. Obstacles | a panel between talker and listener | a talker who is briefly blocked |
| 4. Irregular rooms | L-shaped and similar rooms | hearing someone around a corner |

Sketch of the additions to the template (§4.1). Times are in seconds from the start, with straight lines between points:

```toml
[listener]
path = { t_s = [0.0, 3.0], position_m = [[1.2, 3.6, 1.2], [4.4, 3.0, 1.2]] }
head = { t_s = [1.0, 1.75], yaw_deg = [0.0, 90.0] }

[[obstacle]]                 # a flat panel, given by its corners
corners_m = [[2.5, 2.0, 0.0], [2.5, 2.0, 2.0], [3.1, 2.0, 2.0], [3.1, 2.0, 0.0]]

[room]                       # instead of size_m, for a room that isn't a box
corners_m = [[0, 0], [6, 0], [6, 2.5], [3, 2.5], [3, 5], [0, 5]]
height_m = 2.7
```

- Talkers take a `path` too. Paths must stay inside the room and out of obstacles; `crosim gen` rejects a scene that breaks this.
- Paths and obstacles are part of the manifest, so they are covered by the scene hash.
- **Scoring:** report-only, outside `J`. The rule in §4.6 for moving strata into fitness applies here too.

---

## 5. Rendering

- **Room:** Pyroomacoustics `ShoeBox`, image-source method. Ray tracing is off in v1 so output is repeatable.
- **Head:** `MeasuredDirectivityFile` with the MIT KEMAR SOFA file. Needs the extra package `python-sofa`. The file must be vendored, since the package may try to download it. **[CHECKED]** Free to use with citation.
- **Left/right check:** a test must confirm that a source on the left is louder in the left channel. The SOFA channels are selected by index, not by name. **[CHECKED]**
- **Reflections:** render all of them out to the full reverberation time. Stopping at 8th order gives about 0.2 s of reverberation whatever `rt60_s` says. To make this affordable, `render.py` sums the reflections that share a head direction before applying that direction's response. **[CHECKED]** against Pyroomacoustics' own output.
- **Equalization:** diffuse-field equalize the KEMAR responses, which removes the test loudspeaker and ear canal and sets their level. High-pass the room responses at 80 Hz, where the image-source method builds up a false boom.
- **Units:** samples are in pascals, so absolute level is preserved.
- **Reference (`ref`):** the dry target speech, delay-aligned to the good ear. In moving scenes it follows the changing delay (§5.3).

### 5.1 Microphone models

The open ear always uses KEMAR. The microphones have their own model, because glasses mics sit on the temples, forward of the ear. The scene manifest names both response files by hash, so the model is swappable:

| Model | Source | When |
|---|---|---|
| `kemar_ear` | bundled KEMAR | v1, and tests |
| `glasses_atf` | EasyCom: 1,020 directions, anechoic, dummy head. **[CHECKED]** License is CC BY-NC 4.0, so non-commercial only and not in git | the default since M5a2 |
| `sphere` | calculated for a point on a rigid sphere the size of a head | not built; the fallback if the EasyCom license gets in the way |
| `glasses_measured` | measurements of our own glasses | before trusting any hardware claim |

A model is one response file: a response at each microphone for each direction. A new microphone position needs a new file, not new simulation code.

**Two or five microphones.** The file holds left and right, or left, right, left rear, right rear and center. Programs know them by side: `good`, `deaf`, `good_rear`, `deaf_rear` and `center`, and the speaker is on the good side. Each pair is equalized by itself, so the front two sound the same in either file. With a file for two, the other three microphones hear only their own noise.

How `glasses_atf` is made, by `import_easycom.py`:

- **Position:** the Halo's manual shows a mic on the outside of each temple, just behind the hinge. EasyCom's left temple mic is 29 mm behind the front of the frame, which matches. Its right one is 60 mm back, so the right side here is a mirror image of the left. The front microphones of our own glasses are planned at the same 29 mm.
- **The other three (M5g):** that right one, 60 mm back, is where our rear ones are planned, so it is the right rear, and its mirror image the left rear. EasyCom's front center one is our center one.
- **Time:** the two sets of measurements start their clocks at different moments. EasyCom also measured the dummy head's ears, so its left ear is lined up with KEMAR's. They agree to within 47 µs, less than one sample.
- **Level and tone:** equalized like KEMAR, so that the average over all directions is flat at 0 dB. This assumes that the real device corrects its microphones' average response. **[ASSUMED]**
- **Checked:** sound from the front reaches the mics 0.17 ms before the ear. The shadow for a source at 90° is within about 2 dB of KEMAR's in every band, but for sources 30° to the far side it is much weaker at 2 to 4 kHz.

Add mic self-noise to the device path only. The Halo's T5838 mics are listed at 68 dBA SNR, which is about 26 dBA SPL of self-noise. The IM72D128 chosen for our glasses is listed at up to 72 dBA, so this is on the safe side.

### 5.2 Ear signal

```
mic_x(n)  = target_mic_x(n) + g_snr * noise_mic_x(n) + self_noise_x(n)      x: each microphone
out       = algorithm(mic_good, mic_deaf, mic_good_rear, mic_deaf_rear, mic_center)
ear(n)    = target_ear_good(n) + g_snr * noise_ear_good(n)
            + limiter( (h_speaker * out)(n - L_fixed) )
```

- `L_fixed`: device delay outside the algorithm (§6.3)
- `h_speaker`: speaker response. Flat 200 Hz to 7 kHz **[ASSUMED]**. The small open-ear speaker in our glasses needs measuring, and probably plays less bass.
- `limiter`: fixed, outside the evolved code (§11). Same as the firmware's: instant attack, 100 ms release, hard clip at 85 dB SPL peak.
- Digital full scale is 120 dB SPL peak for both the microphones and the speaker **[ASSUMED]**, so an algorithm with a gain of 1 plays the deaf side at its natural level.

### 5.3 Movement and obstacles (planned for M5e)

Built into `render.py`. TASCAR, an existing tool for moving scenes, was tested and isn't used, because its obstacles and higher-order reflections are wrong for this project (Appendix A).

| Part | Method | Status |
|---|---|---|
| Direct sound and early reflections | Give every path its own delay, level and direction at each sample. Use the nearest measured head direction, and cross-fade over 20 ms when it changes. | **[CHECKED]** in a prototype, up to first order |
| Late reverberation | Calculate it at points along the path and cross-fade between them. | **[ASSUMED]**, the main risk |
| Early to late | Split by reflection order, so nothing is missing or counted twice. | **[CHECKED]** without movement |
| Obstacles | Fresnel diffraction around a flat panel, applied to **every** early path, not only the direct one. Late reverberation ignores obstacles. | formula **[CHECKED]** on paper values only |
| Irregular rooms | Pyroomacoustics `Room.from_corners`, which checks each path against the walls. Late reverberation has to be approximated, because following every reflection takes too long. | early paths **[CHECKED]** in one L-shaped room |

- **Test the late reverberation first.** One position takes about 0.1, 0.3 and 0.6 s per source at reverberation times of 0.3, 0.5 and 0.8 s on an M2, so cost is not the worry. How far apart the points can be without audible or scored differences is.
- **Rendering still happens once,** outside the evolution loop (§2).
- **Limits:** a flat panel is only a rough stand-in for a person, and sound reflected by the obstacle itself is left out.

Tests this needs:

- A scene whose paths don't move matches the static renderer to at least -40 dB below 6.5 kHz.
- A 1 kHz tone heard while walking and turning has less than -60 dB of its energy above 3 kHz, so there are no clicks.
- A 0.6 m wide, 2 m tall panel halfway along a 3 m path loses about 12 dB at 4 kHz behind its middle, and about 6 dB at its edge.
- Rendering twice gives identical files.

### 5.4 From the speaker back to the microphones

The speaker sits close to some of the microphones. If what it plays comes back to them and is amplified again, louder each time, the glasses whistle.

**The path** is a JSON file with one response per microphone: its sound pressure, in taps at 16 kHz, when the ear hears an impulse of 1. `assets/feedback_placeholder.json` is used until the glasses are measured. `feedback.py` writes it, from distances estimated from photos and a point source in free air **[ASSUMED]**:

| Microphone | Speaker, against how loud the ear hears it |
|---|---|
| `good_rear` | +7.4 dB |
| `good` | -1.8 dB |
| `center` | -9.1 dB |
| `deaf`, `deaf_rear` | -20.2 dB |

It can be wrong in both directions: the frame shields some microphones, and a hand near the ear sends more sound back.

**The check.** `crosim` runs the real loop, block by block with the limiter, and finds the **margin**: how much louder the path could be before the program whistles, to within 1 dB. Below 0 it whistles on the path as it is. A whistle is at least 15 dB louder than what the program plays when nothing comes back, and 10 dB louder than the room at a microphone, in one 500 Hz band for a quarter of a second. `gate` tests this on three probes, and `run` also in the first scene of every template, because programs amplify noise and speech differently.

- **On a measured path a program with under 1 dB of margin is rejected** (gate `feedback`). The path is measured if its file says `"measured": true`.
- **On assumed values it is only reported,** like compute (§6.4).
- **Scores leave feedback out,** so they stay comparable. `crosim run --closed-loop` lets the microphones hear the speaker, and shows what that costs.
- **Tested against fixed amplifiers,** whose margin is known: it is found to within about 1 dB, also if they only play half the time.

**Tried first and dropped:** measuring how much louder a faint sound gets on one trip around the loop. For a network that can be far off. A five-microphone network reached +5 dB that way without whistling, because its decisions depend on faint sound, and that never grows loud.

---

## 6. Candidate contract

### 6.1 Interface

Candidates are `no_std` Rust. The same source compiles for the simulator and for the device, through a C ABI if the firmware around it is C or C++. Evolved code stays in safe Rust.

`cros-abi`:

```rust
#![no_std]
pub const FS: usize = 16_000;
pub const BLOCK: usize = 16; // 1 ms

pub type Out = [f32; BLOCK];

#[repr(C)]
pub struct Block {
    pub good: [f32; BLOCK],      // the speaker's side
    pub deaf: [f32; BLOCK],
    pub good_rear: [f32; BLOCK],
    pub deaf_rear: [f32; BLOCK],
    pub center: [f32; BLOCK],
}
```

Programs from before M5g read only the first two, and play exactly what they did.

A complete candidate (plain CROS):

```rust
// EVOLVE-BLOCK-START
use cros_abi::{Block, Out, BLOCK};

pub struct Algo {
    gain: f32,
}

impl Algo {
    pub const fn new() -> Self {
        Self { gain: 1.0 }
    }

    pub fn process(&mut self, x: &Block, y: &mut Out) {
        for n in 0..BLOCK {
            y[n] = self.gain * x.deaf[n];
        }
    }
}
// EVOLVE-BLOCK-END
```

A new `Algo` is created for every scene. It never receives scene IDs, labels, seeds, or clean audio.

### 6.2 Limits

| Limit | Value | How it is checked |
|---|---|---|
| Unsafe code | none | `#![forbid(unsafe_code)]` |
| Heap, `std`, I/O | none | `no_std`, no `alloc` |
| Dependencies | `core`, `cros-abi`, `cros-dsp`, `libm` | build config |
| Macros | allowlist only | AST check with `syn` |
| State size | 64 KiB | `size_of::<Algo>()` |
| Constant tables, weights included | 1,088 KiB | linked section size |
| Stack | 16 KiB **[ASSUMED]** | roughly, by a small stack on the host; target build in M7 |
| Source length | 30,000 characters | OpenEvolve config, then `lint.rs` |
| Output | finite, within ±1.0 full scale | runner |

**The limit on tables was 128 KiB until 2026-12-24.** It was raised for B7, whose network of 384 units has about 1 MB of weights. The E4 has 5.5 MB of permanent memory. The power such a network uses has not been measured.

**Weights.** A candidate `name.rs` may come with `name.weights`, which it reads as `crate::WEIGHTS`, a constant `&[u8]`. The layout is its own business.

**Forbidding unsafe code is not enough.** `include_str!` still compiled under that rule and can read files at build time **[CHECKED]**. Reject `include*!`, `env!`, `option_env!`, `asm!`, `#[path]`, `extern crate` and unknown macros *before* compiling.

### 6.3 Latency

End-to-end budget, mic to speaker: **5 ms**.

| Part | Budget |
|---|---|
| Converters, drivers, output buffer | 2 ms **[ASSUMED]** |
| One input block | 1 ms |
| Algorithm | 2 ms maximum |

`L_fixed` is therefore 3 ms, or 48 samples. The algorithm only ever receives the current block, so it cannot look ahead. It *can* add delay by buffering. The gate measures that by cross-correlating its output with each input while playing independent noise to the two sides, and rejects anything over 32 samples.

It does this for all five microphones. A program that plays the same without the last three is only compared with the first two. Otherwise noise that it never used can resemble its output by chance: that made the gate reject an evolved program with 3 samples of delay for "1,594".

**Programs that are silent on every probe** are measured in the scenes instead, during `crosim run`. Scene sound can't be correlated directly: speech resembles itself a few milliseconds later, and both microphones hear the same talkers. So each scene is played twice, the second time with independent noise 40 dB below each microphone, and the *change* in the output is correlated with that noise. A program is rejected if it is clearly late at any moment, if it is late over all moments together, or if its output follows neither input. Checked 2026-12-23 on 33 scenes:

| Programs | Result |
|---|---|
| The 4 evolved programs that are silent on every probe | 3 or 4 samples, as their filters suggest |
| B2 to B6 and 10 evolved programs that do play on the probes | 0 to 4 samples, and no false alarm in over 40,000 moments |
| One of the silent ones with a delay of 32, 33, 40, 200, 1,590 or 4,000 samples added, or 60 only while the deaf side is loud | all rejected. Its own filters take it over the limit at 32 |

The delay of the kit's converters and drivers hasn't been measured (M7).

### 6.4 Compute

At 1 ms per block:

| Target | Core | Clock | Cycles per block | Candidate limit (50%) |
|---|---|---|---|---|
| Teensy 4.1 | Cortex-M7 | 600 MHz | 600,000 | 300,000 |
| **Alif E8 kit, later E4** | Cortex-M55 | 400 MHz, by datasheet | 400,000 | 200,000 |

- **The target changed, the checks haven't.** The gate still builds for the Teensy's Cortex-M7, and `evolve/system_message.md` still allows 300,000 cycles. Change both before the next evolution run.
- **Counts on the development computer** (Apple M2, in the sandbox), per block. Cycles on the chip can be more or fewer:

| | Until 2026-12-25 | Now | Of which the network |
|---|---|---|---|
| B6 | 184,945 | 128,205 | |
| B7 | 351,064 | 294,324 | |
| B8 | 667,200 | 330,214 | about 165,000 |

- **Same sound, less work.** `cros-dsp`'s Fourier transform now goes through memory in order and does its first two steps together. B6 and B7 play the same as before, byte for byte, on `select`. B8 was also rewritten around its network. Its sound changed by rounding only, at least 60 dB below its level at any sample on `select` and `rank`, and `F` on `select` is the same to four decimals.
- **B6 may fit on the main processor.** B7's and B8's networks belong on a neural unit (§6.5). The gap to the chip will be wider for them, because the M2 does more multiplications at once.
- **A shortcut that changes the sound:** minimum-phase filters can be worked out without any transform, by a recursion over the cepstrum. It is the exact result, but B8 was trained with filters whose tail wraps around after 512 samples, and its gains are so steep that the sound then differs by only 6 to 14 dB below its level. It is an option for the next network, if training uses it too.

- **In the loop:** instruction count on the host, from Valgrind in the sandbox, scaled by a measured factor. Until that factor exists, evolution uses the plain count.
- **For finalists:** real cycle counts on the kit, using its DWT counter.
- Calibrate the factor on at least five baselines before trusting the gate. Until then, report compute but don't reject on it.
- **The count is an average, but the deadline is per block.** A program that does all its work in one block out of four can pass here and miss deadlines on the device. B6 spreads its work on purpose. Measure the worst block in M7.

### 6.5 The network on a neural unit

The E8 kit and the E4 have three neural units from Arm: an Ethos-U85 and an Ethos-U55 with 256 multipliers each at 400 MHz, and a smaller U55. They work in whole numbers, on layers prepared by Arm's compiler, Vela.

**The split.** Every 4 ms, the main processor turns the last 32 ms into 624 features. The unit does one step of the network: features and the memory of the last step go in, 240 gains and the new memory come out. The main processor turns the gains into filters, and plays through them.

**The conversion** (`npu.py`) needs no new training. B8's weights already have 8 bits and a scale for each row, and go over unchanged. Signals get 16 bits. Their ranges are measured on 32 training scenes, times 1.5. The recurrent unit is built from matrix products, sums, products, sigmoids and a tanh, because Vela knows no GRU.

| Result, 2026-12-25 | |
|---|---|
| Left to the main processor by Vela | nothing |
| Sound against the original, 77 `select` scenes | 56 dB below it in the median scene, 43 dB in the worst |
| Gains against the original | 0.01 dB off in the median, 0.1 dB at the 99th percentile |
| `F` on `select`, both with the same microphone noise | +0.4191 and +0.4191 |
| Time for one step, **estimated** by Vela | U55: 0.74 ms. U85: 0.84 ms, or 0.96 ms with the weights in permanent memory |

So one step takes about a fifth to a quarter of its 4 ms.

**What is left for the main processor** is about 165,000 instructions per block on the development computer, against a limit of 200,000 cycles: 84,000 for the filters, 39,000 for listening, and 42,000 for playing and the rest.

- **That is an average, and for another processor.** On an emulated Cortex-M55 it is 258,000 (§6.6).
- **Not checked:** the time is an estimate, with guessed memory latencies (`assets/alif_e8_vela.ini`). The sound was compared using TensorFlow Lite's reference arithmetic on this computer. The unit's own sigmoid and tanh may round differently. Power is unknown. All three need the kit (M7).
- **On the kit,** only Arm's driver is needed. `npu.py` writes Vela's commands and weights as plain files, with one step whose result is known.

### 6.6 The program on the kit

`firmware/` is Zephyr and C around `crates/cros-kit`, which has everything about the sound: levels, algorithm, limiter and mute. Its README has the wiring, the commands and what to do when the kit arrives. **It has not run on the kit.**

**What was tested, 2026-12-25:** three seconds of a rendered scene, and three of noise, through the whole program on an emulated Cortex-M55 (QEMU). The sound is the same as on this computer, bit for bit, with B6, with B8 and with neither. The emulator has no neural unit, so B8's network ran in software there.

**Order of work.** Each block first plays, and then thinks. Its sound is on the way before the slow part begins, so that part may take longer than a block now and then:

| Block of a hop | Work after playing | Instructions |
|---|---|---|
| each | filters the sound and hands it on | 46,000 |
| 1 | listens, starts the neural unit | 280,000 |
| 2 | nothing, while the unit works | 14,000 |
| 3 | reads the gains, makes one and a half pairs of filters | 276,000 |
| 4 | makes the other one and a half | 277,000 |

- **Whether it is fast enough is open.** B8 needs 258,000 instructions per block on average. A vector instruction can take two cycles on this processor. If all did, that would be about 350,000 of the 400,000 cycles, without waiting for memory. The kit reports the real times. If it is too slow, start with the Fourier transform, which is about a third of the work.
- **B6 can't play before it has thought.** Its busiest block takes 357,000 instructions, so it gets one more millisecond of delay on the kit.
- **The emulator found two faults** that tests on this computer couldn't: a stack that was too small, and a compiler error. Rust 1.99.1 can turn whole numbers into wrong fractions for this processor's vector unit. `firmware/check_rust.sh` now stops such a build.
- **Clocks:** microphones and speaker both run from the same 76.8 MHz, so they can't drift apart. The microphones get 768 kHz, which is inside a range that the IM72D128 allows. Alif's example records at 8 kHz.

---

## 7. Scoring

### 7.1 Metrics

| Metric | Package | Role | Measured cost |
|---|---|---|---|
| STOI | `pystoi` | cheap screen | about 0.01 s per 3 s scene |
| HASPI v2 | `pyclarity` | main score | about 2.3 s per 3 s scene |

**[CHECKED]** on one cloud CPU core. HASPI is roughly 200 times slower, which is why the stages exist.

- **HASPI is random by default.** It adds dither from NumPy's global generator. Set `np.random.seed(scene_seed)` before every call, and use the same seed for aided and unaided. **[CHECKED]**
- **HASPI's own time alignment is replaced.** It shifts the signal to wherever it correlates best with the reference. In a sample of 448 noisy clips, 21% moved by more than 5 ms and some by over 100 ms, changing scores by up to 0.32. The renderer already aligns the reference, so `score.py` supplies the known alignment. **[CHECKED]**
- **Audiogram:** normal hearing by default. A personal audiogram may be supplied through a local file that is never committed.
- **Level:** scale so that HASPI's RMS of 1.0 matches its `level1` setting. Don't normalize aided and unaided signals separately, or loudness errors disappear.
- **STOI must earn its place.** Across all baselines, its rank correlation with HASPI must be at least 0.8. Otherwise replace stage 1 with a small HASPI set.
  - **Result, 2026-12-22: stage 1 uses HASPI**, at about 1 s of one core per scene. Across the baselines and ceilings the rank correlation of `J` was 0.77 in M3. With B4 added and the penalty weight at 0.5 it is 0.93. Across the 80 gate settings tried in M4 it is 0.92, but for mean delta it was -0.52. STOI agrees on which settings do harm, not on which ones help.

Both metrics are only predictions of understanding. Listening tests decide what is real.

### 7.2 Fitness

For each scene *i*:

```
delta_i = score(aided_i) - score(unaided_i)
```

Over a set of scenes:

```
J = mean over strata of ( mean delta in stratum )
    - 0.5 * mean( max(0, -delta_i) over the worst 10% of scenes )
```

Mute scores `J = 0`. Useful algorithms score above zero, and hurting a few scenes badly is expensive. The weight of 0.5 was chosen from the M4 results (§8). It is frozen from the first evolution run on.

### 7.3 Stages and score bands

OpenEvolve ranks programs by one number, `combined_score`, even when they stopped at different stages. Without separate bands, a program with a lucky stage 1 score could outrank one that passed stage 3.

With `u = clamp((F + 1) / 2, 0, 1)`, where `F` is `J` in stages 1 and 2, and `(J + 3W) / 2` in stage 3. `W` is the word measure of §7.5:

| Stage | Work | `combined_score` | Continue if |
|---|---|---|---|
| 1a | lint, build, gates | `0.0` on failure | all pass |
| 1b | 99 scenes, HASPI | `0.10 + 0.20u` | `J >= -0.01` |
| 2 | 77 scenes, HASPI | `0.40 + 0.20u` | `J >= 0` |
| 3 | 396 scenes, HASPI and Whisper | `0.70 + 0.30u` if it harms at most 15% of scenes, else `0.60 + 0.10u` | end |

**Near silence:** in any stage, a program that plays more than 20 dB below the deaf-side microphone and has `J < 0.01` stops there with `0.05 + 0.05u`, below every program that plays. Otherwise near-silent programs take over (§9.5). One that plays rarely but helps when it does passes, because its `J` is higher. `J` itself is unchanged, so mute is still 0 in every report.

Measured on 8 cores with 6 scoring processes: about 37 s, 29 s and 159 s, builds included. That is three times as long as before the cocktail-party strata, mostly because of the 10 s scenes. Unaided scores are cached. Listening adds about 30 s to stage 3, because Whisper uses the GPU while HASPI keeps the CPU busy (190 s measured for B6, 2026-12-24). A candidate rejected in any stage scores 0, even if it passed earlier ones.

### 7.4 Reported for every candidate

- `J`, plus mean delta per stratum
- **Harm rate:** share of scenes with `delta < -0.05`
- Worst five scenes
- Measured delay, compute estimate, state size
- Swap-test result
- In stage 3, `W` in total and per stratum, and `F`

---

### 7.5 A second opinion: speech recognition

A program that is trained or evolved on HASPI learns what HASPI likes, which is not always clearer speech. `recognize.py` therefore counts the words that a speech recognizer (Whisper `small.en`) gets right. No program here has been trained on it, but its `W` below guided the choice of B7's training goal and size. For B7 and B8, only Parakeet is independent.

**Result, 2026-12-23: HASPI puts the strongest programs too close together.** On 352 `screen` scenes, with words also counted on 396 `rank` scenes (7,467 words in all):

| | HASPI, mean delta | STOI, mean delta | Speech-to-noise at the ear | Words right | On `rank` |
|---|---|---|---|---|---|
| Unaided | 0 | 0 | 0 | 23.6% | 31.2% |
| B2 | -0.022 | -0.009 | not measured | 21.9% | 30.6% |
| B6 after step 1, without HASPI | +0.098 | +0.095 | +1.7 dB | 32.2% | 40.4% |
| **B6** | **+0.217** | +0.072 | +2.1 dB | **33.0%** | **40.1%** |
| O2 | +0.200 | +0.081 | +5.1 dB | 50.6% | 55.1% |

- HASPI rates B6 above O2, but O2 recovers almost three times as many words.
- **Training toward HASPI doubled the HASPI gain and added no words:** +0.2 points, 95% interval -1.2 to +1.7. STOI went down. Speech stands out 0.4 dB more, so the step isn't empty, but most of it suits HASPI and not a listener. Evolution aims at HASPI too, so expect the same there.
- The recognizer isn't a listener either. It hears one ear's sound, and works worse in noise than people do.

**Decided 2026-12-24: the last stage scores words too,** after the first long run found only programs with a higher `J` and no more words (§9.5). Counting words is too coarse to steer by: most small changes flip no word. `confidence.py` therefore reads the clean transcript to Whisper and takes the probability it gives to each correct next piece of a word. `W` is the mean over a scene, minus the same without a device, averaged over the strata as in §7.2.

| Change from B6, 396 `rank` scenes | `J` | `W` (standard errors) | Parakeet, probability of the words | Parakeet, words right |
|---|---|---|---|---|
| Best three of the long run | up to +0.006 | -0.006 to -0.007 (-4.7 to -5.7) | -0.005 to -0.006 (-1.6 to -2.0) | -0.2 points (-0.4 to -0.7) |
| B6 played 3 dB louder | -0.001 | -0.007 (-4.2) | -0.007 (-2.0) | +0.2 points (+0.6) |
| O2 | -0.060 | +0.125 (+20) | +0.133 (+12) | +13.6 points (+12) |

- **`F = (J + 3W) / 2`:** B6 has a `J` of +0.211 and a `W` of +0.063, so the 3 makes both count about equally. It is a choice, not a measurement.
- **Large differences are certain, small ones are not.** Parakeet, a recognizer built and trained differently, agrees about O2. About the four small changes it only leans the same way, and by words right it sees no difference. So `W` stops evolution from collecting gains in `J` that cost words, but a difference in `W` of 0.006 is not proof that a program is less clear.
- `W` leaves room above B6, which `J` doesn't. Most of it is in `front_diffuse`, `cocktail_around` and `front_noise_deaf`.
- The harm limit still goes by HASPI alone.
- The same audio gives exactly the same `W` on the same computer.
- Runs from before this can't be resumed with it, because their scores mean something else. `evolve.py` refuses.

**The final check, decided 2026-12-23, recognizer changed 2026-12-24:** the best programs of a run are also compared by words right, and none counts as better than B6 unless it gets at least as many. `words.py` does this:

- **Which recognizer:** Parakeet CTC 0.6B. Whisper did this until it became part of the score. Never tune, train or evolve on Parakeet, or nothing independent is left.
- **Which programs:** the five with the highest `combined_score`, if that is above B6's in the same run. `--finalists` compares more.
- **Which scenes:** all 748 of `screen` and `rank`, played in the sandbox by the run's own copy of `crosim`.
- **When:** B6's words are counted before anything is bought, so a broken recognizer stops the run while it is still free. The finalists are compared at the end.
- **The count decides, not the interval.** The 95% interval is printed next to it. It is 1 to 1.5 points either way, so a program that changes nothing about the words passes about half the time. Passing means "not shown to be worse", not "clearer".
- The models that write the programs are told about this rule, but not the counts.
- **Tried on B6 played 3 dB louder, with Whisper:** `J` is the same (+0.210 against +0.211), but it gets 92 fewer of the 7,467 words right (-2.4 to -0.1 points), so it doesn't count. Parakeet would let it through on the 396 `rank` scenes, but its `F` is lower than B6's.

---

## 8. Baselines

| ID | Algorithm | Purpose |
|---|---|---|
| B0 | unaided | zero point |
| B1 | mute | must equal B0 exactly |
| B2 | plain CROS | today's simple approach |
| B3 | gate: turn CROS down when the deaf side is noisier | hand-written rule |
| B4 | B3 with parameters tuned by ordinary search | **the one to beat** |
| B5 | per-frequency-band version of B3 | stronger evolution seed |
| B6 | small neural network that sets band gains (§9.6) | is learning worth it? **Yes** |
| B7 | B6 with a larger network, trained toward a speech model's features too (§9.6) | the best with two microphones |
| B8 | B7's method with five microphones and the feedback path (§9.6) | **the best so far** |
| O1 | per-scene best of B0 and B2, chosen with the answer key | ceiling for simple switching |
| O2 | ideal mask using the clean stems | rough ceiling for filtering |

O1 and O2 cheat on purpose. They show how much improvement is available.

**Go/no-go:** if O2 is less than 0.05 above B4 in mean delta, the simulator has too little headroom. Fix the scenes or metric before spending on tokens.

**Result, 2026-12-22** (224 `screen` scenes, HASPI): O2 is 0.177 above B4 in mean delta, 95% interval 0.152 to 0.202, so there is headroom. But the test is weaker than intended, because B4 is almost mute: it plays the deaf side at 6% and only when that side is clearly noisier. O2 is also 0.190 above the untuned B3, which does play.

**Repeated with glasses microphones, 2026-12-23: still go.** The results above had the microphones at the ears. With `glasses_atf`, O2 is 0.194 above the retuned B4 (0.171 to 0.218) and 0.204 above B3. B4 is still almost mute, for the same reason. Against the same scenes with the microphones at the ears:

| Mean delta | At the ears | Glasses | Change, 95% interval |
|---|---|---|---|
| B2 | -0.024 | -0.015 | +0.009 (-0.001 to +0.019) |
| B3 | -0.014 | -0.010 | +0.004 (-0.007 to +0.014) |
| B5 | -0.013 | -0.013 | +0.000 (-0.010 to +0.011) |
| O2 | +0.176 | +0.194 | +0.018 (+0.006 to +0.029) |

So where the microphones sit matters little to these algorithms, which only turn whole bands up or down. It may matter more to ones that use the timing between microphones.

**Repeated with the cocktail-party strata in fitness, 2026-12-23: still go.** O2 is 0.200 above the retuned B4 (0.182 to 0.219) on 352 `screen` scenes. B4 is almost mute again, at `J = -0.003`. No setting of this gate beats silence, and the best one that plays a clear amount harms scenes for almost no gain.

**B6 is the first program that beats silence, 2026-12-23.** It was trained on other talkers and other rooms, and its design was chosen on `select`. It was scored on these two splits only after that:

| | `screen` (352 scenes) | `rank` (396 scenes) |
|---|---|---|
| `J` | +0.207 | +0.211 |
| Mean delta | +0.217 | +0.225 |
| Above B4, 95% interval | +0.199 to +0.236 | +0.207 to +0.244 |
| Harmed scenes | 1% | 2% |

| Mean delta | B2 | B6 | O2 | B6 on `rank` | B6, words right, `screen` / `rank` |
|---|---|---|---|---|---|
| `good_noise_deaf` | -0.147 | +0.130 | +0.010 | +0.114 | +1 / +5 |
| `deaf_noise_good` | +0.101 | +0.398 | +0.409 | +0.338 | +21 / +31 |
| `front_noise_deaf` | -0.056 | +0.289 | +0.331 | +0.301 | +13 / +1 |
| `front_noise_good` | +0.019 | +0.312 | +0.268 | +0.309 | +22 / +20 |
| `front_diffuse` | -0.025 | +0.172 | +0.242 | +0.213 | +2 / +3 |
| `deaf_quiet` | +0.052 | +0.155 | +0.112 | +0.178 | +1 / -3 |
| `front_quiet` | -0.046 | +0.093 | -0.015 | +0.102 | 0 / -2 |
| `cocktail_deaf` | -0.068 | +0.240 | +0.218 | +0.255 | +16 / +15 |
| `cocktail_good` | -0.010 | +0.311 | +0.237 | +0.316 | +18 / +21 |
| `cocktail_around` | +0.003 | +0.061 | +0.152 | +0.109 | 0 / +3 |
| `cocktail_turns` | -0.066 | +0.229 | +0.238 | +0.244 | +8 / +7 |

The last column is the change in percentage points. Each stratum has only a few hundred words, so differences of a few points mean nothing.

- **The gain is real, but smaller than HASPI says** (§7.5). O2 is no longer a ceiling for HASPI. It still is one for words.
- **One competing voice is where B6 helps, not a busy table.** In `cocktail_around` it gains little by HASPI and almost nothing in words. In quiet, HASPI reports a gain and the words show none.
- **B6 does more than CROS.** It also plays a cleaned copy of the good side, so part of its gain is ordinary noise reduction.
- **It needs its own microphones, but not badly.** On the seven older strata with the microphones at the ears, which it never heard in training, mean delta falls from +0.221 to +0.171 and harm rises from 1% to 7%. Still, training and scoring share one simulator, so real glasses may cost it more.

**B7 beats B6, 2026-12-24.** Every choice was made on held-back training rooms and on `select`. It was scored on these splits, and heard by Parakeet, only once after that:

| | B6 | B7 | Difference, 95% interval |
|---|---|---|---|
| `F` on `rank` (396 scenes) | +0.200 | **+0.263** | +0.051 to +0.075 |
| `J` on `rank` | +0.211 | **+0.233** | +0.009 to +0.035 |
| `W` on `rank` | +0.063 | **+0.098** | +0.029 to +0.041 |
| Harmed on `rank` | 2.3% | 1.5% | |
| `F` on `screen` (352 scenes) | +0.216 | **+0.288** | +0.060 to +0.085 |
| Words right by Parakeet, both splits, of 8,209 | 3,608 | **4,043** | +4.2 to +6.4 points |

With no device, Parakeet gets 2,276 words right. By situation, 68 scenes each:

| Words right by Parakeet | No device | B6 | B7 | B7 against B6, points, 95% interval |
|---|---|---|---|---|
| `good_noise_deaf` | 48% | 54% | 57% | -1.4 to +5.9 |
| `deaf_noise_good` | 5% | 42% | 42% | -3.2 to +2.8 |
| `front_noise_deaf` | 27% | 45% | 50% | **+0.8 to +8.5** |
| `front_noise_good` | 9% | 41% | 46% | **+2.0 to +9.3** |
| `front_diffuse` | 22% | 31% | 36% | **+1.3 to +8.8** |
| `deaf_quiet` | 87% | 86% | 87% | -1.9 to +3.4 |
| `front_quiet` | 91% | 90% | 91% | -0.9 to +3.5 |
| `cocktail_deaf` | 20% | 40% | 47% | **+3.4 to +12.0** |
| `cocktail_good` | 12% | 36% | 50% | **+10.1 to +19.3** |
| `cocktail_around` | 1% | 2% | 4% | -0.7 to +4.0 |
| `cocktail_turns` | 14% | 35% | 44% | **+6.1 to +11.5** |

- **B7 gains most where voices compete,** and in noise from the front or all around.
- **`cocktail_around` is unsolved.** Almost no words come through, with or without a device.
- It is one training run with one seed.

**B8, with five microphones, beats B7, 2026-12-25.** It was checked once on `select`, where nothing had to change. Then it was scored on these splits, and heard by Parakeet, once:

| | B7 | B8 | Difference, 95% interval | B8 with feedback |
|---|---|---|---|---|
| `F` on `rank` (396 scenes) | +0.263 | **+0.362** | +0.083 to +0.117 | +0.322 |
| `J` on `rank` | +0.233 | **+0.299** | +0.049 to +0.084 | +0.264 |
| `W` on `rank` | +0.098 | **+0.142** | +0.035 to +0.053 | +0.127 |
| Harmed on `rank` | 1.5% | 1.5% | | 2.8% |
| `F` on `screen` (352 scenes) | +0.288 | **+0.400** | +0.095 to +0.129 | +0.351 |
| Words right by Parakeet, both splits, of 8,209 | 4,043 | **4,761** | +7.2 to +10.4 points | 4,518 |
| Margin to whistling, `screen` / `rank` | -4.4 / -9.4 dB | **+7.5 / +8.8 dB** | | |

The last column and row use the assumed path (§5.4). There B7 whistles, and its `F` on `rank` falls to -0.655, far worse than no device.

| Words right by Parakeet | No device | B7 | B8 | B8 against B7, points, 95% interval | B8 with feedback |
|---|---|---|---|---|---|
| `good_noise_deaf` | 48% | 57% | 52% | -8.7 to +0.0 | 52% |
| `deaf_noise_good` | 5% | 42% | 48% | **+2.7 to +9.1** | 47% |
| `front_noise_deaf` | 27% | 50% | 59% | **+5.2 to +13.8** | 53% |
| `front_noise_good` | 9% | 46% | 56% | **+5.7 to +15.3** | 50% |
| `front_diffuse` | 22% | 36% | 45% | **+4.9 to +14.1** | 42% |
| `deaf_quiet` | 87% | 87% | 90% | +0.0 to +7.6 | 90% |
| `front_quiet` | 91% | 91% | 94% | **+0.7 to +5.6** | 93% |
| `cocktail_deaf` | 20% | 47% | 58% | **+5.1 to +15.7** | 55% |
| `cocktail_good` | 12% | 50% | 55% | **+1.7 to +8.1** | 50% |
| `cocktail_around` | 1% | 4% | 16% | **+7.0 to +18.5** | 12% |
| `cocktail_turns` | 14% | 44% | 60% | **+11.4 to +20.9** | 58% |

| B8 on `rank` | Mean delta | `W` |
|---|---|---|
| `good_noise_deaf` | +0.100 | -0.008 |
| `deaf_noise_good` | +0.391 | +0.277 |
| `front_noise_deaf` | +0.373 | +0.106 |
| `front_noise_good` | +0.393 | +0.264 |
| `front_diffuse` | +0.335 | +0.126 |
| `deaf_quiet` | +0.218 | +0.031 |
| `front_quiet` | +0.101 | +0.009 |
| `cocktail_deaf` | +0.350 | +0.195 |
| `cocktail_good` | +0.431 | +0.209 |
| `cocktail_around` | +0.277 | +0.166 |
| `cocktail_turns` | +0.430 | +0.184 |

- **`cocktail_around` moves for the first time,** from 4% to 16% of the words. That is still far too few to follow a conversation.
- **`good_noise_deaf` is the weak spot.** With the talker on the good side and noise on the deaf side, B8 is probably worse than B7. Why hasn't been looked into.
- **Feedback costs about a third of the gain over B7,** by Parakeet's words, and B8 stays ahead of B7 without feedback: +4.3 to +7.4 points.
- **Not taken apart:** B8 has more microphones, filters between them, and practice with feedback. Which part brings how much wasn't tested.
- It is one training run with one seed, and it is scored with the simulated microphones and feedback path that it was trained on. Real glasses may cost it more.

**Decided from the first results, 2026-12-22:**

- The penalty weight in §7.2 went from 2.0 to 0.5. At 2.0, O2 itself scored below silence (`J = -0.156`); at 0.5 it scores +0.093. Silence still beats all 80 gate settings at 0.5, so B4 stays the winner. The search that found it aimed at 2.0.
- Rule 2 in §1 became a fixed limit of 15% of scenes, half of what plain CROS harms. It used to be "no more than B4", but B4 harms none and O2 harms 9%.

---

## 9. OpenEvolve integration

Pin `openevolve==0.4.1`. It accepts Rust, custom feature dimensions, cascade stages, and a different LLM provider per model. **[CHECKED]**

### 9.1 LLM backends

| Model family | `provider` | Login |
|---|---|---|
| Claude | `claude_code` | Claude Code CLI login |
| Codex | `codex_app_server` | ChatGPT login through the Codex CLI |
| Gemini | `openai` | API key, using Google's OpenAI-compatible URL |

Any of them can also use the `openai` provider with an API key and a compatible URL. Check that your plan allows automated use before running long loops on a subscription login. For Claude, read on 2026-12-23: the [terms](https://code.claude.com/docs/en/legal-and-compliance) allow signing in to the unmodified command with your own plan, but its limits "assume ordinary, individual usage", and nothing says whether hundreds of scripted calls count as that.

### 9.2 Config

Model names are examples. Set them to whatever is current.

```yaml
max_iterations: 200
checkpoint_interval: 10
random_seed: 42
language: "rust"
file_suffix: ".rs"
diff_based_evolution: true
full_rewrite_probability: 0.15
max_code_length: 30000
enforce_evolve_blocks: true

llm:
  models:
    - name: "sonnet"
      provider: "claude_code"
      weight: 0.4
      timeout: 300
      max_budget_usd: 0.50
    - name: "gpt-5.3-codex"
      provider: "codex_app_server"
      weight: 0.3
      timeout: 300
      reasoning_effort: "medium"
    - name: "gemini-flash-latest"
      provider: "openai"
      weight: 0.3
      timeout: 300
      api_base: "https://generativelanguage.googleapis.com/v1beta/openai/"
      api_key: "${GEMINI_API_KEY}"

prompt:
  include_artifacts: true
  max_artifact_bytes: 8192
  system_message: |
    You design low-latency audio algorithms for people who hear with one ear.
    Input: 1 ms blocks from a good-side mic and a deaf-side mic.
    Output: sound ADDED to the good ear, which already hears the room.
    You cannot cancel sound that reaches the open ear.
    Improve speech understanding without making any scene worse.
    Write safe no_std Rust. No heap, no I/O, no new dependencies.
    Added delay must stay under 2 ms, so avoid long FFT windows.

database:
  num_islands: 4
  population_size: 400
  migration_interval: 25
  feature_dimensions: ["log2_instructions", "mean_gain_db"]
  feature_bins: 10

evaluator:
  timeout: 2400
  max_retries: 0
  cascade_evaluation: false # evaluator.py has its own stages
  parallel_evaluations: 1
```

The settings in use are in [`evolve/config.yaml`](evolve/config.yaml); the example above shows all three model families.

**Starting programs, chosen 2026-12-23 for M5d.** The pilot's 19 programs and the web trial's 4 were scored again on today's scenes: first on the 99 of stage 1, then the best and most different four that play on all 396 of `rank`.

| | `J`, 99 `screen` scenes | `J`, `rank` | Mean, `rank` | Harmed, `rank` |
|---|---|---|---|---|
| **B6** | +0.208 | +0.211 | +0.225 | 2% |
| **Pilot, iteration 11** | -0.027 | -0.036 | -0.002 | 7% |
| **Pilot, iteration 17** | -0.028 | -0.044 | -0.002 | 9% |
| Pilot, iteration 5 | -0.032 | -0.059 | -0.005 | 15.2% |
| Pilot, iteration 20 | -0.042 | -0.077 | -0.005 | 17% |
| B5 | -0.109 | -0.120 | -0.007 | 29% |
| B2 | -0.146 | -0.156 | -0.012 | 28% |

| Island | Starts from | Research |
|---|---|---|
| 0 | B6 | must |
| 1 | Pilot, iteration 17 | must |
| 2 | B6 | may |
| 3 | Pilot, iteration 11 | may |

- **B6 starts two islands**, because no other program is close. Islands 0 and 2 then differ only in research, which makes that comparison fairer.
- **The other two keep a different idea alive** until the first migration, after about 100 iterations. Programs migrate to both neighbors, so B6's line then reaches islands 1 and 3. Neither pilot program gains anything on average by itself.
- B3, B5 and B2 are clearly worse than the pilot's programs. B4 is almost silent.

### 9.3 Evaluator adapter

`evaluator.py` exposes one function, `evaluate`, which takes a program path, runs the stages in §7.3 and returns an `EvaluationResult`. It doesn't use OpenEvolve's cascade, because that puts tracebacks with local file paths into the next prompt. **[CHECKED]**

- It must return `combined_score`, `log2_instructions` and `mean_gain_db`, including for a rejected candidate.
- Feature values must be raw numbers. OpenEvolve does the binning, in equal steps, so instructions are given as a logarithm.
- **A fault in the evaluator is not a score.** It raises an error, OpenEvolve drops the program, and the model client stops buying more.
- **Kill your own subprocesses.** OpenEvolve's timeout stops waiting, but doesn't end the evaluation thread. Every child process needs its own shorter timeout.
- Keep `parallel_evaluations` at 1 and spread scenes across cores inside the evaluator. Raise it only after measuring.

### 9.4 Feedback to the model

Return short, useful text: compiler errors, the gate that failed, per-stratum deltas, and a description of the worst scenes, such as "target front, babble deaf side, 0 dB". Never return file paths, scene IDs, seeds, or validation results.

### 9.5 Budget and repeatability

- Run 20 iterations first, then record cost per iteration and the share of candidates reaching each stage.
- Set a spending limit with each provider. `max_total_tokens` is a soft limit that counts only the usage backends report.
- **Pilot result, 2026-12-23:** $0.07 and 44 s per iteration with Claude Sonnet 5.6. Of 20 iterations, 19 gave a program, all 19 passed the gates, 3 reached stage 2 and 1 reached stage 3. At that rate 200 iterations cost about $15 and take about 2.5 hours, or more if better programs reach stage 3.
- **No program beat silence,** and the best were almost silent. Mute scored 0.85, so near-silent programs outranked every useful one, and migration would have spread them to all islands. Fixed in M5b (§7.3).
- **Expect the M5d run to take 9 to 14 hours and about $35, an estimate.** Scoring B6 takes 180 s, because it passes all three stages, against 30 s for a program that stops at the first. B6 is also three times as long as the pilot's seeds, so prompts cost more. Measured without buying anything: preparing takes 12 minutes, and comparing one program with B6 by words 5 minutes.
- **First M5d run, 2026-12-23, stopped short:** 140 of 200 iterations, half with Claude Opus 5.6 and half with Sonnet 5.6, in 7.5 hours and for $54. Then every call failed, most likely at the account's usage limit, and the last 60 iterations bought nothing.
  - **No program counts as better than B6.** The five best had a higher `J` (+0.215 to +0.217, against +0.211) but got 25 to 39 fewer words right.
  - **Opus did not clearly pay:** $0.57 per call against $0.22, a best `J` of +0.217 against +0.215, and 28 of 56 programs in the last stage against 36 of 62.
- **A run ends when calls stop working.** After three failed calls in a row the client writes the last error to `stop`, and `evolve.py` ends the run, scores what is paid for and saves a checkpoint. `--resume` goes on from there. After a crash it goes on from the last checkpoint, at most a few iterations back.
- **The source limit went from 20,000 to 30,000 characters.** It protects nothing on the device, where instructions, state and constants have limits of their own. It threw out 21 of the 140 programs, all of which pass every other gate. B6 has 11,500 characters, and its descendants had grown to between 17,000 and 20,000. The model is now also told how long a program is.
- **Every parent comes with its feedback.** By default OpenEvolve only passes on that of the 100 oldest programs, so 6 of the 118 programs were written without it.
- Model output can't be reproduced. Save every prompt, response, program and score. Any program's *score* must be reproducible.

### 9.6 Tools and learned algorithms

**Decided 2026-12-23:** the models that write candidates may use tools, and any kind of solution is welcome: found by web search, learned from data, or a neural network.

**Web research, in use.** The model can search and read the web. It still can't read files or run code on this computer, because the clean stems it is scored against are here (§10.3). Whatever it finds, its program goes through the same lint, sandbox and gates.

Allowed to search but not told to, the model never did, in 4 iterations out of 4. So islands 0 and 1 must read a source before writing code, and islands 2 and 3 may choose. That also shows whether research pays. A call with research costs about $0.17 and 77 s, against $0.10 and 53 s without, so 200 iterations come to about $27 at list prices.

**Neural networks, done in M5c.** Weights go in a file next to the candidate (§6.2). B6 is the first program to use one:

- **What it hears:** every 4 ms, the last 32 ms of both microphones, as the level of 48 bands on either side and how alike the two sides are in each band. Sound from straight ahead is nearly the same on both sides, so this holds the direction.
- **What it is:** a recurrent network (GRU) with 112 units, 108,000 weights of 8 bits.
- **What it sets:** a gain from -40 to +12 dB for each band **and each microphone**. With perfect gains, this path gains +0.19 on 44 `select` scenes using both microphones, against +0.12 with the deaf side alone, which was tried with gains 4 ms sooner.
- **How it plays:** the gains become two minimum-phase filters of 128 taps. The delay gate measures 2 samples.
- **Timing:** gains take effect 8 ms after the sound they come from. The work in between is spread over four blocks, about 128,000 instructions each on average on the development computer. Waiting 4 ms less would gain about 0.02.

**Training.** `train.py` mixes new scenes for every step from 2,200 simulated rooms and 250 talkers of `train-clean-100`, none of whom is in a scoring split. Everything up to the ear is included: microphones, network, speaker, limiter and the open ear. The network never sees an ideal mask. It learns from the sound at the ear:

1. 5,000 steps toward the measure behind STOI: 53 minutes on the M2's GPU.
2. 4,000 steps toward STOI's measure plus twice an approximation of HASPI that has a gradient (`soft_haspi.py`): 2 hours. The approximation ranks improvements like HASPI, with a rank correlation of 0.75 to 0.8. STOI's measure manages 0.5 to 0.7.

**GPU: use it for training, not for scoring.** Measured 2026-12-23 on the M2's 10-core GPU, with PyTorch 2.16.0:

| Work | GPU against CPU | Decision |
|---|---|---|
| Training a network of dilated convolutions, 120,000 weights | about 3 times faster | use the GPU |
| Training a GRU of the same size | no faster, and slower in small batches | prefer convolutions |
| Mixing training scenes (room, two mics, spectrum) | about 4 times faster | use the GPU |
| HASPI | not tried | stay on the CPU |
| Rendering scored scenes | not tried | stay on the CPU; it runs once and is cached |

- B6 is a GRU all the same, because a convolution would need more than the 64 KiB of state to remember as long.
- At that speed, one pass over 100 hours of speech takes about 1.5 minutes on the GPU and 4 on the CPU, before mixing and loading. The CPU figures are rough, because another job was running.
- **Why not HASPI:** its time is spread over many small steps, the largest being filters that work through the sound one sample at a time. It also uses 64-bit numbers, which Apple's GPU doesn't support, so scores would change and every baseline would need rescoring. Spreading scenes across CPU cores already works.
- The training script takes `--device cpu`, `mps` or `cuda`, and picks a GPU if there is one. Nothing may *need* a GPU: CI and scoring run without one.
- PyTorch needs no dependency group of its own, because `pyclarity` already brings it in.
- **GPU training may not repeat exactly.** Save the weights, their hash, the seed and the settings. The *score* of a saved weights file must still be reproducible (§2), and it is, because the candidate runs as Rust on the CPU.

**Decided 2026-12-23: B6 will be an evolution seed** (results in §8). Its weights stay fixed during a run, and evolution changes the program around them. Every program in a run can read them. Letting evolution change the training itself would add hours per iteration, so not yet.

**B7, done in M5f.** The same inputs, bands and filters as B6. Two things changed, each tested by itself on 528 scenes from held-back training rooms and talkers:

| | `F` | `J` | `W` |
|---|---|---|---|
| B6 | +0.249 | +0.274 | +0.075 |
| New goal, still 112 units | +0.286 | +0.264 | +0.102 |
| **New goal and 384 units (B7)** | **+0.313** | **+0.289** | **+0.112** |
| B7 with the three weak situations drawn twice as often | +0.309 | +0.288 | +0.110 |

- **The goal:** the second step replaces STOI's measure with the likeness of the sound at the ear to the clean speech inside a speech model, WavLM base plus, layer 8 (`speech_features.py`). It counts 5 times, next to twice the approximation of HASPI. Across 10 systems this likeness followed the change in `W` better than STOI's measure or the approximation of HASPI: rank correlations of about 0.64, 0.45 and 0.37 per scene.
- **The size:** 384 units, 998,112 parameters, 1,019,136 bytes of weights and 24,452 bytes of state. The plan asked for at least +0.010 in `W` over 112 units. It got +0.0099 (95% interval +0.006 to +0.014) on these scenes and +0.030 on `select`, and the larger network was chosen knowing that.
- **More practice on the weak situations didn't help:** -0.0002 in `W` there (-0.006 to +0.006).
- **What limits B6's design is how well it picks gains, not its structure.** With perfect gains, the same bands and filters reach a `W` of +0.150.
- **Training time** on an RTX 3060: 15 minutes for the first step and 85 for the second.
- `train.py` has the same goal as the script that trained B7, checked by comparing scores and gradients on the same scenes. It draws scenes in a slightly different order, so it makes a similar network, not the same file.

**B8, done in M5g.** B7's goal, bands, delay before gains take effect, and steps, with three changes:

- **What it hears:** the level of 48 bands at each of the five microphones, and how alike each band is, timing included, between four pairs: the two sides, front and rear on either side, and the good side and the center.
- **How it plays:** fixed filters of 32 taps, learned in training, mix the five microphones into five beams. The network sets the gain of each band of each beam. Gains alone can only add microphones up. Filters can also subtract one from another, which keeps out sound from one direction. The gate measures 19 samples of delay.
- **Feedback in training:** in 3 of 4 scenes the microphones also hear the speaker, over the assumed path (§5.4) made 20 dB quieter to 3 dB louder. There is also a small cost when sound would come back less than 6 dB weaker than it was. Each microphone is off by about 1 dB and 0.05 samples at random, so that no beam relies on a perfect match.

It has 352 units, 1,051,056 parameters, 1,077,376 bytes of weights and 49,260 bytes of state. It has fewer units than B7 because the limit on tables (§6.2) leaves no room for more. Training took 51 minutes for the first step and 108 for the second, on the RTX 3060. After the first step `F` on `select` was +0.235, after the second +0.414, against +0.339 for B7.

B6's, B7's and B8's weights were trained with the EasyCom microphones, so they are for non-commercial use and not in git (`DATA_LICENSES.md`). Train again once the microphones of our own glasses are measured.

---

## 10. Preventing cheating

### 10.1 Sandbox

Lint, compile and run every candidate in a container with no network, a read-only file system, CPU and memory limits, and a hard timeout. The runner feeds audio over a pipe. Clean stems stay outside the container. The container is defined in `Containerfile`; `crosim` runs in it as the only trusted program.

### 10.2 Known exploits and tests

Each needs a test containing a deliberately bad candidate:

| Exploit | Defense |
|---|---|
| Mute | scores exactly 0 |
| Extreme loudness | limiter, plus unnormalized scoring |
| Long buffering, always or only during speech | delay gate |
| Silence on the gate's probes, to hide a delay | delay measured in the scenes |
| NaN or infinite output | runner rejects |
| Endless loop or panic | timeout, abort |
| Reading files at build time | macro allowlist |
| Memorizing scenes | separate validation and holdout |

### 10.3 Holdout isolation

The LLM command-line tools may be able to read local files. OpenEvolve runs Codex in a read-only sandbox, which prevents writing but not reading, so Codex isn't used yet. OpenEvolve would start Claude Code as a normal CLI process with its tools on. `python/claude_client.py` replaces that: web search and page reading only, no settings, no project instructions, and an empty folder.

So keep validation and holdout data on a separate machine, or under a user account that the evolution process can't read. An ignored folder in the repository is not isolation.

---

## 11. Safety

The listener may have only one working ear.

- The output limiter lives in firmware, **outside** evolved code, and always runs last.
- Set fixed output ceilings and verify them on the bench fixture before anyone wears the device: passive cap at most 90 dB SPL peak, firmware limiter at most 85 dB SPL peak ([docs/safety.md](../docs/safety.md#limits)). Never raise them to get more loudness.
- Then the listener sets the gain with the [self-fit procedure](../docs/safety.md#self-fit), which starts with a baseline digits-in-noise test. Repeat both steps whenever the output hardware, codec gain or ceiling changes.
- The speaker in our glasses is new, so all of this has to be measured for it. Nothing has been yet.
- Add a physical off switch and a watchdog that mutes on a missed deadline.
- First hardware tests go into measurement gear, not an ear.
- This is a research project, not a medical device.

---

## 12. Milestones

Each is sized to be one Claude Code prompt or a short sequence. Don't start one until the last one's checks pass.

**Order since 2026-12-24,** when the glasses became the goal: M5f, M5g, M7, M6. M5e and M8 come later.

**M0: Workspace and contract**
- Workspace, pinned versions, CI, `cros-abi`, and plain CROS building as a host library
- *Done when:* the §6.1 example builds, and an `unsafe` block and an `include_str!` are both rejected

**M1: Scenes and rendering**
- `crosim gen`, `render.py`, cache
- *Done when:* rendering twice gives identical files, the left/right test passes, and changing any input changes the hash

**M2: Runner and open ear**
- Streaming runner, mixer, delay, limiter, gates
- *Done when:* mute output equals unaided sample for sample, a known 32-sample delay passes, and 33 fails

**M3: Scoring and baselines**
- STOI, seeded HASPI, fitness, B0 to B3, B5, O1, O2
- *Done when:* repeated scores match exactly, `J(mute) = 0`, plain CROS helps in `deaf_quiet`, and the STOI check in §7.1 is reported

**M4: Tuning and go/no-go**
- `tune.py` with Optuna or CMA-ES to produce B4, then a headroom report
- *Done when:* the §8 decision is written down with charts per stratum

**M5a: OpenEvolve pilot**
- Adapter, sandbox, 20-iteration run, web tools for the model
- *Done when:* all exploit tests pass and cost per iteration is known

**M5a2: Separate ear and microphone signals**
- Ear and microphone stems (§3, §5.2), and a glasses microphone model (§5.1). It comes before M5b so that those scenes, and the training data in M5c, aren't made twice
- Render the scenes again, retune B4, rescore every baseline, and repeat the go/no-go check in §8
- *Done when:* with `kemar_ear` as the microphone model every score is unchanged, and the baselines are written down for the glasses model
- **Done 2026-12-23.** With `kemar_ear`, all 525 scenes have byte-identical stems, and all 224 `screen` scenes sound identical at the ear for every baseline. The glasses results are in §8

**M5b: Cocktail-party scenes**
- The four strata in §4.6, with every baseline and O2 scored on them
- *Done when:* the headroom on each stratum is written down, and moving them into fitness is decided yes or no
- **Done 2026-12-23: yes, they are in fitness** (§4.6)

**M5c: A learned baseline**
- Weights file, training split, training script that can use a GPU, and B6 (§9.6)
- *Done when:* B6 is scored on every stratum, and using it as an evolution seed is decided yes or no
- **Done 2026-12-23: yes, B6 will be a seed.** Results are in §8, the method in §9.6

**M5d: Long evolution run**
- 200 iterations, on the fitness decided in M5b, with web research on
- *Done when:* the run finishes within budget, and its best program is scored on every stratum, cocktail-party ones included
- **Prepared 2026-12-23:** the starting programs (§9.2), the rule about words (§7.5) and the delay of silent programs (§6.3)
- **First run, 2026-12-23:** stopped after 140 iterations, and nothing beat B6 by words (§9.5)

**M5e: Moving scenes and obstacles** (later)
- A head-direction input for algorithms, from a simulated compass and accelerometer (§13 question 4)
- The four steps in §4.7, in order, starting with the late-reverberation test in §5.3
- *Done when:* the tests in §5.3 pass, every baseline and the best evolved program are scored on the new scenes, and moving them into fitness is decided yes or no

**M5f: B7, a better trained network**
- B6's design trained toward the features of a speech model instead of STOI, then a larger network
- *Done when:* it has a higher `F` than B6 on `rank`, and Parakeet gets more words right with it on `screen` and `rank`, with a 95% interval above zero. Or when the plan's stopping rules say no
- **Planned 2026-12-24** from short trials. Trained the same day on a separate Linux computer
- **Done 2026-12-24: yes, on both counts.** `F` on `rank` is +0.263 against +0.200, and Parakeet gets 4,043 of 8,209 words right against 3,608 (+4.2 to +6.4 points). Results are in §8, the method in §9.6
- **Left open:** speed and power on the glasses (M7), `cocktail_around`, and whether B7 becomes an evolution seed

**M5g: Five microphones and feedback**

For the five microphones in [GLASSES.md](../GLASSES.md):
- [x] **Renderer:** bring in the five-microphone version from the branch `mic-comparison`, where it was used only to [compare ideal filters](../PROGRESS.md#results-worth-knowing)
- [x] **Program interface:** pass five signals, and keep two-microphone programs working
- [x] **Runner and gates:** feed and test programs with five signals
- [x] **Feedback:** a path from the speaker back to each microphone, with placeholder values until the glasses are measured
- [x] **Training:** teach a network with five microphones, the way B7 was trained (§9.6)
- *Done when:* every two-microphone program keeps its score, a five-microphone network is trained and scored on every stratum, and a program that whistles on the measured feedback path is rejected
- **Done 2026-12-25, except that nothing is measured yet:**
  - **Same scores:** B1 to B7 and two evolved programs play the same sound as before, byte for byte, in the scenes they were rerun on. B2, B4 to B7 and the evolved two were rerun on all of `screen` and `rank`, B1 and B3 on `screen`
  - **Five microphones:** B8 beats B7 on `rank` by +0.099 in `F`, and by 4,761 words to 4,043 with Parakeet. Every stratum is in §8, the method in §9.6
  - **Whistling:** the gate rejects it on a path marked as measured, and tests prove it with made-up paths. The path of our glasses can only be measured in step 3 of GLASSES.md
- **Left open:** the real feedback path, speed and power on the glasses (M7), and `good_noise_deaf`

**M6: Does evolution help?**
- Compare the best evolved program with B4 on validation, giving tuning the same number of evaluations
- *Done when:* the §1 criteria are answered yes or no, and either result is published

**M7: Hardware check**
- B6 on the Alif kit, then B8 with its network on a neural unit (§6.5), real cycle counts, measured delay and power, mic recordings replayed through the simulator (GLASSES.md, step 2)
- **Ready 2026-12-25:** the program (§6.6), tested on an emulated processor only
- *Done when:* the kit's output matches the host within 1e-4, and the assumed values in this spec are replaced with measured ones

**M8: Public leaderboard**
- Submission format, holdout server, scoring rules, docs

---

## 13. Open questions

1. What are the real delay, speaker response and speaker-to-microphone path of our glasses? (M7, and step 3 of GLASSES.md) M5g uses assumed values for the path (§5.4).
2. Do HASPI gains match what one-ear listeners report?
3. Is 16 kHz enough? It keeps sound up to 8 kHz and halves the compute compared with 32 kHz.
4. Can compass and accelerometer data help choose the target? The Halo hardware page lists no gyroscope. Nick's Answer: Yes a compass and accelerometer can help choose the target. If the Halo does not have one, I will build the smart glasses solution that does have it. **Since then:** our own glasses replaced the Halo, and no such sensor is in their plan yet. **Next:** M5e gives algorithms the head's direction as an input, since it only matters once heads turn.
5. How should the target rule in §4.6 work while the head is turning, or when the target walks out of the front 30°? This must be answered in M5e.
6. Is "the listener faces the talker" the right target rule for cocktail-party scenes (§4.6)? The alternatives are a sample of the wanted voice, or a control the wearer sets. Nick's Answer: I think we should allow a participant to use models or hardware to determine wo the right target is. For example if it can parse out the context of the sound to figure out if that person is talking to the listener. **Next:** §4.6 now scores whoever is talking to the listener, and facing them is only one clue. Testing context needs recordings of real conversations, and scenes where the person in front is not the target. No milestone has these yet.
7. How should evolution treat programs that are almost silent? **Answered in M5b:** they rank below every program that plays, unless they gain something (§7.3).
8. How should the gate measure delay for a program that is silent on every probe but plays in scenes? **Answered in M5d:** in the scenes themselves, with faint noise added (§6.3).

---

## Appendix A: What was checked

Tested 2026-12-22 on a two-core cloud machine with Python 3.13 and Rust 1.97.

| Item | Result |
|---|---|
| Versions | `openevolve` 0.4.1 (Apache-2.0), `pyroomacoustics` 0.11.1 (MIT), `pyclarity` 0.9.0 (MIT) |
| Rendering | two sources, 8th-order reflections, KEMAR: about 0.6 s per scene; repeat render identical |
| HASPI | about 2.3 s per 3 s clip; identical when seeded, varies slightly when not |
| STOI | about 0.012 s per 3 s clip |
| Safe Rust and `include_str!` | compiles, so the macro check is required |
| Mixed Claude, Codex and Gemini config | loads and selects the right backend for each; no model calls were made |

**First look at the problem.** One room, one target, plain CROS with 5 ms delay, HASPI from 0 to 1:

| Layout | SNR | Unaided | Plain CROS |
|---|---|---|---|
| Target good side, noise deaf side | 6 dB | 0.69 | 0.55 |
| Target good side, noise deaf side | 0 dB | 0.25 | 0.35 |
| Target deaf side, noise good side | 6 dB | 0.17 | 0.37 |
| Target front, noise deaf side | 6 dB | 0.53 | 0.40 |

At 6 dB the expected pattern appears: plain CROS hurts in two layouts and helps in one. The 0 dB row goes the other way, so single scenes are noisy. Draw conclusions only from many paired scenes.

**TASCAR, tested 2026-12-23 and not used.** [TASCAR](https://github.com/gisogrimm/tascar) 0.239.3 renders moving scenes with obstacles. It was run in a container and joined to our KEMAR responses through its nearest-speaker receiver. Errors are below 6.5 kHz.

| Test | Result |
|---|---|
| Direct sound and first-order reflections, four box rooms | matches `render.py` to about -35 dB |
| Second and third order | up to 2 and 4 dB too loud at the ears. It checks only the last wall of each path, so third order plays 163 paths where 63 are real |
| Walking, head turn, moving talker | matches our prototype to about -35 dB, one audio block late |
| Clicks, energy above 3 kHz from a 1 kHz tone | -58 dB; our prototype has -84 dB, the same as standing still |
| Obstacles in 0.239.3 | ignored when more than 1 m from the talker. `ngon_t::intersection` returns meters where its caller expects a fraction of the path |
| Obstacles in 0.238.1 | work, but block too much: 48 dB at 4 kHz where diffraction theory gives 12 dB. In both versions they affect only the direct sound |

Look again if its obstacles and path check are fixed. It could still serve as an independent check on movement.

**Not checked:** late reverberation while moving, obstacles in `render.py`, compute estimates against real cycle counts, and anything on real hardware.

## Appendix B: References

- OpenEvolve: https://github.com/algorithmicsuperintelligence/openevolve
- Pyroomacoustics: https://github.com/LCAV/pyroomacoustics
- TASCAR, tested and not used: https://github.com/gisogrimm/tascar
- Clarity tools, including HASPI: https://github.com/claritychallenge/clarity
- SPEAR Challenge, glasses-mounted mics: https://imperialcollegelondon.github.io/spear-challenge/
- Alif E4 datasheet: https://alifsemi.com/download/ADTS0015
- Halo hardware, the source of the microphone position: https://docs.brilliant.xyz/halo/hardware/
- ShinkaEvolve, an alternative to OpenEvolve: https://github.com/SakanaAI/ShinkaEvolve
