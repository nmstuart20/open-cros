"""Train a network that sets the gain of each frequency band (SPEC §9.6). B6:

    uv run train.py ../data/train ../cache/train/first --haspi-weight 0
    uv run train.py ../data/train ../cache/train/second --start ../cache/train/first/network.pt

The README has the exact settings of B6, B7 and B8.

Every step mixes new scenes: a room from `responses.py`, speech from the `train` split,
the microphones, the network, the speaker, the limiter and the open ear. HASPI can't be
trained on directly, so the network learns to raise an approximation of it
(`soft_haspi.py`) and the measure behind STOI. The first is three times slower, so a first
run without it saves time. B7's second run replaces STOI's measure with what a speech model
hears (`speech_features.py`). The verdict is left to HASPI itself and to recognizers that
no training uses.

Training on a GPU may not repeat exactly. The score of the saved weights does.
"""

import argparse
import hashlib
import json
import queue
import threading
import time
import tomllib
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch
from scipy.io import wavfile
from torch.nn import functional

from feedback import MICS
from feedback import load as load_feedback
from network import FIVE_HIDDEN, FRAME, FS, HIDDEN, FiveNetwork, Network
from render import P_REF, one_turn
from responses import PLACES, placed_sources
from soft_haspi import soft_haspi
from speech_features import SpeechFeatures, load

SAMPLES = 4 * FS
# Talk before the scene starts, whose echoes are still heard.
BEFORE = 12_800
# The share of rooms and talkers that only check progress.
CHECK_SHARE = 0.1
CHECK_BATCHES = 8

# The device, as in crates/crosim/src/device.rs.
FULL_SCALE_PA = 20.0
FIXED_DELAY = 48
CEILING_PA = 0.355656
RELEASE_SAMPLES = 0.1 * FS
SELF_NOISE_PA = 3.9905e-4

# STOI, but up to 7 kHz.
STOI_FRAME, STOI_HOP = 512, 256
STOI_BANDS = 17
STOI_LOWEST_HZ = 150.0
STOI_SEGMENT = 24  # 384 ms
STOI_ACTIVE_DB = 40.0

# How far real microphones differ from the measured ones, as standard deviations. A beam
# that needs a perfect match would fail on real glasses.
MISMATCH_DB, MISMATCH_SAMPLES = 1.0, 0.05

# How often sound goes around the loop while training, and how much louder or quieter than
# in the file the path is in each scene, in dB. In this share of the scenes there is none.
ROUNDS = 2
PATH_DB = (-20.0, 3.0)
NO_PATH_SHARE = 0.25
# Sound should come back at least this much weaker than it was. The cost of missing that by
# 1 dB, against measures that are all below 1.
LOOP_MARGIN_DB = 6.0
LOOP_COST = 0.05

# How much more it matters to make a scene worse than to make it better.
HARM_WEIGHT = 1.0


class Material:
    """Rooms and recordings, either for training or for checking progress."""

    def __init__(self, folder, checking):
        self.folder = folder
        rooms = (folder / "responses/index.jsonl").read_text().splitlines()
        rooms = [json.loads(line) for line in rooms]
        # `gen` groups scenes by template, so take every tenth.
        every = round(1 / CHECK_SHARE)
        self.rooms = [r for i, r in enumerate(rooms) if (i % every == 0) == checking]
        self.responses = np.memmap(
            folder / "responses/responses.f32", dtype=np.float32, mode="r"
        )
        catalog = tomllib.loads((folder / "sources.toml").read_text())["source"]
        self.recordings = defaultdict(list)
        for source in catalog:
            digest = hashlib.sha256(source["groups"][0].encode()).digest()
            if (digest[0] < 256 * CHECK_SHARE) == checking:
                self.recordings[source["kind"]].append(source["path"])
        self.audio = {}

    def recording(self, rng, kind):
        """A random stretch, long enough for one scene and what comes before it."""
        length = BEFORE + SAMPLES
        while True:
            path = self.recordings[kind][rng.integers(len(self.recordings[kind]))]
            if path not in self.audio:
                self.audio[path] = wavfile.read(self.folder / path, mmap=True)[1]
            audio = self.audio[path]
            if len(audio) >= length:
                start = rng.integers(len(audio) - length + 1)
                return audio[start : start + length].astype(np.float32) / 32768

    def scene(self, rng):
        """One dict for each source in a random room."""
        room = self.rooms[rng.integers(len(self.rooms))]
        scene = room["scene"]
        talkers = 1 + len(scene.get("more_targets", []))
        change = int(rng.integers(FS, SAMPLES - FS))
        turns = [[0, change], [change, SAMPLES]]
        rng.shuffle(turns)
        sources = []
        for number, (placed, found) in enumerate(
            zip(placed_sources(scene), room["responses"], strict=True)
        ):
            begin, size = found["offset"], found["samples"]
            response = self.responses[begin : begin + len(PLACES) * size]
            is_target = number < talkers
            sources.append(
                in_room(
                    self.recording(rng, placed["kind"]),
                    response.reshape(len(PLACES), size),
                    found["arrival"],
                    turns[number] if is_target and talkers == 2 else None,
                )
                | {"is_target": is_target, "level_db": placed.get("level_db", 0.0)}
            )
        return {
            "sources": sources,
            "target_db": scene["target_level_db_spl"] + rng.uniform(-2, 2),
            "snr_db": scene["snr_db"] + rng.uniform(-2, 2),
            "stratum": scene["stratum"],
        }

    def batch(self, rng, size):
        scenes = [self.scene(rng) for _ in range(size)]
        arrays = stack(scenes, int(rng.integers(2**31)))
        return arrays, [scene["stratum"] for scene in scenes]


def in_room(audio, response, arrival, turn=None):
    """What `mix` needs to know about one source. `audio` is `BEFORE + SAMPLES` long.
    With a `turn`, its talker is only heard from the first of those samples to the
    second."""
    if turn:
        placed = {"start_sample": turn[0], "span": turn}
        heard = one_turn(audio[BEFORE:], placed, SAMPLES)
        audio = np.pad(heard, (BEFORE, 0)).astype(np.float32)
    response = response[:, :BEFORE]
    first = BEFORE - arrival
    return {
        "audio": audio,
        "response": np.pad(response, ((0, 0), (0, BEFORE - response.shape[1]))),
        "dry": audio[first : first + SAMPLES],
        "span": turn or [0, SAMPLES],
    }


def stack(scenes, noise_seed):
    """One set of arrays with the sources of all scenes."""
    sources = [source for scene in scenes for source in scene["sources"]]
    owner = [i for i, scene in enumerate(scenes) for _ in scene["sources"]]
    arrays = {
        key: torch.from_numpy(np.stack([source[key] for source in sources]))
        for key in ["audio", "response", "dry"]
    }
    arrays |= {
        key: torch.tensor([source[key] for source in sources])
        for key in ["span", "is_target", "level_db"]
    }
    arrays |= {
        key: torch.tensor([scene[key] for scene in scenes], dtype=torch.float32)
        for key in ["target_db", "snr_db"]
    }
    return arrays | {"owner": torch.tensor(owner), "noise_seed": noise_seed}


def rms(x):
    return torch.sqrt(torch.mean(x**2, dim=-1) + 1e-20)


def mismatch(batch, size, rng):
    """A gain for each scene, microphone and FFT bin, as if no two were quite alike."""
    scenes = len(batch["snr_db"])
    level, late = torch.randn(2, scenes, len(MICS), 1, generator=rng)
    turn = 2 * np.pi * torch.arange(size // 2 + 1) / size
    gain = 10 ** (level * MISMATCH_DB / 20)
    return torch.polar(gain.expand(-1, -1, len(turn)), -late * MISMATCH_SAMPLES * turn)


def mix(batch, real_mics=False):
    """What the ear and the microphones hear, and the clean speech, in pascals. Levels are
    set as in render.py. With `real_mics`, the microphones differ a little."""
    size = BEFORE + SAMPLES
    owner, scenes = batch["owner"], len(batch["snr_db"])
    rng = torch.Generator().manual_seed(batch["noise_seed"])
    response = torch.fft.rfft(batch["response"], size)
    if real_mics:
        found = mismatch(batch, size, rng).to(owner.device)[owner]
        response = torch.cat([response[:, :2], response[:, 2:] * found], dim=1)
    # Circular, but only the part before the scene wraps around.
    wet = torch.fft.irfft(torch.fft.rfft(batch["audio"])[:, None] * response, size)
    wet = wet[..., BEFORE:]
    now = torch.arange(SAMPLES, device=owner.device)
    talking = (now >= batch["span"][:, :1]) & (now < batch["span"][:, 1:])
    share = talking.float().mean(-1)
    level = rms(wet[:, 0] * talking) / torch.sqrt(share)
    dry_level = rms(batch["dry"] * talking) / torch.sqrt(share)

    pressure = P_REF * 10 ** (batch["target_db"] / 20)
    is_target = batch["is_target"].float()
    gain = 10 ** (batch["level_db"] / 20) / level

    def total(sound, gain):
        out = torch.zeros(scenes, *sound.shape[1:], device=owner.device)
        return out.index_add(0, owner, sound * gain.view(-1, *[1] * (sound.ndim - 1)))

    target = total(wet, gain * is_target) * pressure[:, None, None]
    noise = total(wet, gain * (1 - is_target))
    noise = (
        noise
        * (pressure / rms(noise[:, 0]) * 10 ** (-batch["snr_db"] / 20))[:, None, None]
    )
    ref = total(batch["dry"], is_target / dry_level) * pressure[:, None]

    heard = target + noise
    hiss = torch.randn(scenes, len(MICS), SAMPLES, generator=rng).to(owner.device)
    microphones = heard[:, 2:] + SELF_NOISE_PA * hiss
    return ref, heard[:, 1], (microphones / FULL_SCALE_PA).clamp(-1, 1)


def speaker_response(size):
    """Second-order Butterworth filters at 200 Hz and 7 kHz, at each FFT bin."""
    z = np.exp(-2j * np.pi * np.arange(size // 2 + 1) / size)
    response = 1
    for cutoff, sign in [(200.0, -1), (7000.0, 1)]:
        w = 2 * np.pi * cutoff / FS
        alpha = np.sin(w) / np.sqrt(2)
        b = (1 - sign * np.cos(w)) / 2 * (1 + sign * z) ** 2
        response = response * b / (1 + alpha - 2 * np.cos(w) * z + (1 - alpha) * z**2)
    return torch.tensor(response, dtype=torch.complex64)


def limit(x):
    """The firmware's limiter. Its level follows peaks at once and then falls steadily, so
    in decibels it is a running maximum on a slope."""
    slope = torch.arange(x.shape[-1], device=x.device) / RELEASE_SAMPLES
    level = torch.exp(
        torch.cummax(torch.log(x.abs() + 1e-9) + slope, -1).values - slope
    )
    return x * torch.clamp(CEILING_PA / level, max=1.0)


def device(played):
    """What the ear hears of the device, in pascals."""
    size = SAMPLES + 1536
    spectrum = torch.fft.rfft(played * FULL_SCALE_PA, size)
    sound = torch.fft.irfft(spectrum * speaker_response(size).to(played.device), size)
    return functional.pad(limit(sound[:, : SAMPLES - FIXED_DELAY]), (FIXED_DELAY, 0))


def aided(unaided, played):
    """Adds the device's sound to the open ear."""
    return unaided + device(played)


class Loop:
    """The way back from the speaker to the microphones (SPEC §5.4)."""

    def __init__(self, path, where):
        taps = torch.from_numpy(load_feedback(path)).to(where)
        self.size = SAMPLES + taps.shape[-1]
        self.response = torch.fft.rfft(taps, self.size)
        # At the bins of the network's filters, the speaker included.
        strength = torch.fft.rfft(taps, FRAME).abs()
        self.strength = strength * speaker_response(FRAME).to(where).abs()

    @torch.no_grad()
    def heard(self, network, microphones, seed):
        """The microphones when they also hear the device. Going around a few times comes
        close to the real loop, as long as sound comes back weaker each time."""
        rng = torch.Generator().manual_seed(seed)
        level, chance = torch.rand(2, len(microphones), 1, 1, generator=rng)
        level = PATH_DB[0] + (PATH_DB[1] - PATH_DB[0]) * level
        gain = 10 ** (level / 20) * (chance >= NO_PATH_SHARE)
        gain = gain.to(microphones.device) / FULL_SCALE_PA
        heard = microphones
        for _ in range(ROUNDS):
            sound = torch.fft.rfft(device(network(heard)), self.size)[:, None]
            back = torch.fft.irfft(sound * self.response, self.size)[..., :SAMPLES]
            heard = (microphones + gain * back).clamp(-1, 1)
        return heard

    def excess_db(self, network, taps):
        """How far the loop gain is above the margin, at the worst frequency of each hop.
        Adds up all microphones as if they were in step, which they may be somewhere."""
        gains = network.gain_from_each(taps)
        loop = (gains * self.strength[: gains.shape[2]]).sum(2)
        loop_db = 20 * torch.log10(loop + 1e-6)
        return functional.relu(loop_db + LOOP_MARGIN_DB).amax(-1).mean()


def stoi_bands():
    hz = np.arange(STOI_FRAME // 2 + 1) * FS / STOI_FRAME
    centers = STOI_LOWEST_HZ * 2 ** (np.arange(STOI_BANDS) / 3)
    rows = [(hz >= c * 2 ** (-1 / 6)) & (hz < c * 2 ** (1 / 6)) for c in centers]
    return torch.tensor(np.array(rows), dtype=torch.float32)


def match(ref, ear):
    """How well the loudness of each band rises and falls with the clean speech, from 0
    to 1 for each scene. Skips moments when nobody talks."""
    window = torch.hann_window(STOI_FRAME, device=ref.device)
    bands = stoi_bands().to(ref.device)

    def envelopes(x):
        spectrum = torch.fft.rfft(x.unfold(-1, STOI_FRAME, STOI_HOP) * window)
        return torch.sqrt((spectrum.real**2 + spectrum.imag**2) @ bands.T + 1e-14)

    clean, heard = envelopes(ref), envelopes(ear)
    loudness = 20 * torch.log10(clean.square().sum(-1).sqrt())
    active = loudness > loudness.amax(-1, keepdim=True) - STOI_ACTIVE_DB

    def segments(x):
        x = x.unfold(1, STOI_SEGMENT, STOI_SEGMENT // 4)
        x = x - x.mean(-1, keepdim=True)
        return x / (x.norm(dim=-1, keepdim=True) + 1e-7)

    correlation = (segments(clean) * segments(heard)).sum(-1).mean(-1)
    weight = active.float().unfold(1, STOI_SEGMENT, STOI_SEGMENT // 4).mean(-1)
    return (correlation * weight).sum(-1) / weight.sum(-1)


class Match:
    """`match`, used like the other measures."""

    def reference(self, ref):
        return ref

    def score(self, ref, ear):
        return match(ref, ear)


def improvements(network, batch, measures, loop=None, real_mics=False):
    """By measure and for each scene, against no device. Also how much the device risks
    whistling, if there is a `loop`."""
    ref, unaided, microphones = mix(batch, real_mics)
    if loop:
        microphones = loop.heard(network, microphones, batch["noise_seed"])
    taps = network.filters(microphones)
    heard = aided(unaided, network.play(microphones, taps))
    found = {}
    for name, measure in measures.items():
        clean = measure.reference(ref)
        with torch.no_grad():
            before = measure.score(clean, unaided)
        found[name] = measure.score(clean, heard) - before
    return found, loop.excess_db(network, taps) if loop else torch.zeros(())


def value(delta):
    """Counts losses twice, so that the network learns when to stay out of the way."""
    return (delta - HARM_WEIGHT * functional.relu(-delta)).mean()


def prefetch(make, count, workers=3, ahead=6):
    """Yields `make(0)`, `make(1)` and so on, made in the background."""
    slots = [queue.Queue(max(1, ahead // workers)) for _ in range(workers)]

    def work(worker):
        for i in range(worker, count, workers):
            slots[worker].put(make(i))

    for worker in range(workers):
        threading.Thread(target=work, args=(worker,), daemon=True).start()
    for i in range(count):
        yield slots[i % workers].get()


def to_device(arrays, device):
    return {
        key: value.to(device) if torch.is_tensor(value) else value
        for key, value in arrays.items()
    }


@torch.no_grad()
def set_scales(network, batches):
    found = []
    for batch in batches:
        _, _, microphones = mix(batch)
        found.append(network.features(microphones).flatten(0, 1))
    found = torch.cat(found)
    network.mean.copy_(found.mean(0))
    network.scale.copy_(1 / (found.std(0) + 1e-3))


@torch.no_grad()
def check(network, batches):
    """Mean improvement in `soft_haspi` over held-back rooms and talkers, in all and by situation."""
    by_stratum = defaultdict(list)
    for batch, strata in batches:
        haspi = {"haspi": soft_haspi(SAMPLES, batch["owner"].device)}
        found = improvements(network, batch, haspi)[0]["haspi"]
        for stratum, delta in zip(strata, found.tolist(), strict=True):
            by_stratum[stratum].append(delta)
    means = {stratum: float(np.mean(d)) for stratum, d in sorted(by_stratum.items())}
    return float(np.mean(list(means.values()))), means


def best_device():
    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else "cpu"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data", type=Path, help="recordings, catalog and responses")
    parser.add_argument("out", type=Path, help="folder for the results")
    parser.add_argument("--steps", type=int, default=5000)
    parser.add_argument(
        "--five", action="store_true", help="use all microphones, as B8"
    )
    parser.add_argument("--hidden", type=int, help="units; B7 has 384")
    parser.add_argument(
        "--feedback",
        type=Path,
        help="path from the speaker to the microphones, which the network learns to live with",
    )
    parser.add_argument(
        "--match-weight", type=float, default=1.0, help="of STOI's measure in the goal"
    )
    parser.add_argument("--haspi-weight", type=float, default=2.0)
    parser.add_argument(
        "--speech-weight", type=float, default=0.0, help="needs `transformers`"
    )
    parser.add_argument("--batch", type=int, default=24)
    parser.add_argument("--rate", type=float, default=2e-3)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--check-every", type=int, default=500)
    parser.add_argument("--device", default=best_device(), help="cpu, mps or cuda")
    parser.add_argument("--start", type=Path, help="weights to go on from (network.pt)")
    args = parser.parse_args()
    weights = {
        "match": args.match_weight,
        "haspi": args.haspi_weight,
        "speech": args.speech_weight,
    }
    weights = {name: weight for name, weight in weights.items() if weight > 0}
    if not weights:
        parser.error("nothing to learn: every weight is 0")
    args.out.mkdir(parents=True, exist_ok=True)
    args.hidden = args.hidden or (FIVE_HIDDEN if args.five else HIDDEN)

    where = torch.device(args.device)
    torch.manual_seed(args.seed)
    material = Material(args.data, checking=False)
    held_back = Material(args.data, checking=True)
    checks = [
        (to_device(arrays, where), strata)
        for arrays, strata in (
            held_back.batch(np.random.default_rng([0, i]), args.batch)
            for i in range(CHECK_BATCHES)
        )
    ]

    make_measure = {
        "match": Match,
        "haspi": lambda: soft_haspi(SAMPLES, where),
        "speech": lambda: SpeechFeatures(load(where)),
    }
    measures = {name: make_measure[name]() for name in weights}

    loop = Loop(args.feedback, where) if args.feedback else None
    network = (FiveNetwork if args.five else Network)(args.hidden).to(where)
    if args.start:
        network.load_state_dict(torch.load(args.start, map_location=where))
    else:
        first = [
            material.batch(np.random.default_rng([1, i]), args.batch) for i in range(4)
        ]
        set_scales(network, [to_device(arrays, where) for arrays, _ in first])
    optimizer = torch.optim.AdamW(network.parameters(), lr=args.rate, weight_decay=1e-2)
    schedule = torch.optim.lr_scheduler.OneCycleLR(
        optimizer, args.rate, total_steps=args.steps, pct_start=0.05
    )

    settings = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}
    log = (args.out / "log.jsonl").open("w")
    print(json.dumps({"settings": settings}), file=log, flush=True)

    def make(step):
        rng = np.random.default_rng([2, args.seed, step])
        return material.batch(rng, args.batch)[0]

    start = time.monotonic()
    recent, excesses = [], []
    for step, arrays in enumerate(prefetch(make, args.steps), 1):
        batch = to_device(arrays, where)
        found, excess_db = improvements(network, batch, measures, loop, args.five)
        gain = sum(weights[name] * value(delta) for name, delta in found.items())
        loss = LOOP_COST * excess_db - gain
        optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(
            network.parameters(), 1.0, error_if_nonfinite=True
        )
        optimizer.step()
        schedule.step()
        recent.append(-loss.detach())
        excesses.append(excess_db.detach())
        if step % args.check_every == 0 or step == args.steps:
            overall, by_stratum = check(network, checks)
            entry = {
                "step": step,
                "seconds": round(time.monotonic() - start),
                "training": float(torch.stack(recent).mean()),
                "held_back": overall,
                "loop_excess_db": float(torch.stack(excesses).mean()),
                "strata": by_stratum,
            }
            recent, excesses = [], []
            print(json.dumps(entry), file=log, flush=True)
            print(
                f"{step}: {entry['training']:+.4f} in training, HASPI about {overall:+.4f} held back, "
                f"{entry['seconds']} s",
                flush=True,
            )
            torch.save(network.state_dict(), args.out / "network.pt")

    learned = network.to_bytes()
    (args.out / "network.weights").write_bytes(learned)
    digest = hashlib.sha256(learned).hexdigest()
    print(json.dumps({"weights_sha256": digest}), file=log, flush=True)
    print(f"{len(learned)} bytes of weights, SHA-256 {digest}")


if __name__ == "__main__":
    main()
