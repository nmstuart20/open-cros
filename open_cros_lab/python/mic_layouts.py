"""How much would more microphones help? Compares ideal filters for 2 to 5 of them.

    uv run mic_layouts.py ../../../open_cros/open_cros_lab ../cache/mics --per-template 18

The first folder holds the scenes, recordings and responses, and is only read.

Layouts are made of five microphones on the glasses, all from EasyCom's measurements:
one behind each hinge (`glasses.sofa`), one further back on each temple (its channel 4,
the left a mirror image of the right) and one in the front center (its channel 2).

For each layout, three devices play to the good ear, all through the same speaker,
limiter and delay as every candidate:

- `front`: a fixed beam toward the front that knows nothing about the scene. It could be
  built.
- `beam`: the best filter for each microphone that doesn't change during the scene, from
  the clean stems (a multichannel Wiener filter that leaves the target's level alone). A
  ceiling for beamforming.
- `mask`: `beam` and then the ideal mask of O2. With one microphone this is O2.
"""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from functools import cache, lru_cache
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, lfilter
from scipy.spatial import KDTree

import render
from import_easycom import LEFT_EAR, LEFT_TEMPLE, lag_behind, mirrored, read_easycom
from render import DEFAULT_HEAD, FS, Head, equalize, load_head, sha256, unit_vectors

# Counted from 0 in EasyCom's file.
FRONT_CENTER, RIGHT_REAR = 1, 3
# In the order of `Glasses`: left, right, front center, left rear, right rear.
LAYOUTS = {
    "2_sides": ["deaf", "good"],
    "3_sides_front": ["deaf", "good", "center"],
    "4_two_per_side": ["deaf", "good", "deaf_rear", "good_rear"],
    "5_all": ["deaf", "good", "deaf_rear", "good_rear", "center"],
}

# As in crates/crosim/src/device.rs.
FULL_SCALE_PA = 20.0
FIXED_DELAY = 48
CEILING_PA = 0.355656
RELEASE = np.float32(np.exp(-1.0 / (0.1 * FS)))
SELF_NOISE_PA = 3.9905e-4

FRAME, HOP = 512, 256
WINDOW = np.sin(np.pi * np.arange(FRAME) / FRAME)

# As loud as O2 in the baselines. The fixed beam leaves more noise in, so it is also tried
# more quietly.
GAIN_DB, QUIETER_DB = 12.0, 6.0

# How far real microphones differ from the ones that the filters were made for.
MISMATCH_DB, MISMATCH_DEG = 1.0, 5.0
# Self-noise that the fixed beam allows for, against the noise of the room. It keeps the
# beam from canceling so sharply that a small mismatch ruins it.
CAUTION = 0.01


class Glasses:
    """All five microphones, for `render.render`."""

    def __init__(self, easycom):
        irs, azimuth, colatitude, fs = read_easycom(easycom)
        irs, azimuth, colatitude = map(np.ma.getdata, (irs, azimuth, colatitude))
        self.directions = unit_vectors(azimuth, colatitude)
        lag = lag_behind(Head(DEFAULT_HEAD), irs[:, LEFT_EAR], self.directions, fs)
        shift = round(np.median(lag) * fs)

        def ready(*sides):
            """In time with KEMAR and equalized, as `import_easycom.py` does it."""
            sides = np.stack(sides, axis=1)
            sides = np.pad(sides, [(0, 0), (0, 0), (max(0, -shift), 0)])
            return equalize(sides[..., max(0, shift) :], fs)

        left, rear = irs[:, LEFT_TEMPLE], irs[:, RIGHT_REAR]
        self.irs = np.concatenate(
            [
                ready(left, mirrored(left, azimuth, colatitude)),
                ready(irs[:, FRONT_CENTER]),
                ready(mirrored(rear, azimuth, colatitude), rear),
            ],
            axis=1,
        )
        self._tree = KDTree(self.directions)
        # Directions near the poles stand closer together.
        self.area = np.sin(colatitude) / np.sin(colatitude).sum()

    def nearest(self, directions):
        return self._tree.query(directions)[1]


glasses = lru_cache(maxsize=1)(Glasses)


def order(deaf_side):
    """Where each microphone is in `Glasses`."""
    left = {"deaf": 0, "good": 1, "center": 2, "deaf_rear": 3, "good_rear": 4}
    right = {"deaf": 1, "good": 0, "center": 2, "deaf_rear": 4, "good_rear": 3}
    return left if deaf_side == "left" else right


def spectra(x):
    """(..., sample) to (..., frame, bin), as in crates/crosim/src/oracle.rs."""
    count = -(-x.shape[-1] // HOP) + 1
    padded = np.zeros((*x.shape[:-1], (count + 1) * HOP))
    padded[..., HOP : HOP + x.shape[-1]] = x
    at = np.arange(count)[:, None] * HOP + np.arange(FRAME)
    return np.fft.rfft(padded[..., at] * WINDOW, axis=-1)


def sound(frames, samples):
    parts = np.fft.irfft(frames, FRAME, axis=-1) * WINDOW
    y = np.zeros((len(parts) + 1) * HOP)
    for n, part in enumerate(parts):
        y[n * HOP : n * HOP + FRAME] += part
    return y[HOP : HOP + samples]


def wiener(target, noise):
    """The fixed weights, (bin, mic), with the best share of target in the output, whose
    target is as loud as at mic 0 in every bin.

    A Wiener filter alone also turns down bins with much noise. That is the mask's work:
    done twice, it makes the target so quiet that more microphones look worse than one.
    """

    def covariance(x):
        return np.einsum("mtf,ntf->fmn", x, x.conj()) / x.shape[1]

    wanted = covariance(target)
    total = wanted + covariance(noise)
    size = np.trace(total, axis1=1, axis2=2).real[:, None, None]
    total += (1e-9 * size + 1e-30) * np.eye(len(target))
    weights = np.linalg.solve(total, wanted[:, :, :1])[..., 0]
    heard = np.einsum("fm,fmn,fn->f", weights.conj(), wanted, weights).real
    return weights * np.sqrt(wanted[:, 0, 0].real / (heard + 1e-30))[:, None]


@cache
def front_beam(easycom, mics):
    """Weights, (bin, mic), that keep what mic 0 hears from the front and let through as
    little as possible of sound from everywhere else."""
    head = glasses(easycom)
    responses = np.fft.rfft(head.irs[:, mics], FRAME, axis=-1).transpose(2, 0, 1)
    front = responses[:, head.nearest([1.0, 0.0, 0.0])]
    around = np.einsum("fdm,fdn,d->fmn", responses, responses.conj(), head.area)
    size = np.trace(around, axis1=1, axis2=2).real[:, None, None] / len(mics)
    around = around + CAUTION * size * np.eye(len(mics))
    weights = np.linalg.solve(around, front[..., None])[..., 0]
    passed = np.sum(weights.conj() * front, axis=1, keepdims=True)
    return weights / passed.conj() * front[:, :1].conj()


def through(weights, x):
    return np.einsum("fm,mtf->tf", weights.conj(), x)


def ideal_mask(target, noise):
    wanted, rest = np.abs(target) ** 2, np.abs(noise) ** 2
    return (target + noise) * (wanted / (wanted + rest + 1e-30))


def aided(unaided, output):
    """`aided` in crates/crosim/src/device.rs. `output` is in pascals."""
    x = np.clip(output / FULL_SCALE_PA, -1, 1)
    x = lfilter(*butter(2, 200.0, "highpass", fs=FS), x)
    x = lfilter(*butter(2, 7000.0, "lowpass", fs=FS), x) * FULL_SCALE_PA
    envelope, gains = 0.0, np.ones(len(x))
    for n, size in enumerate(np.abs(x).tolist()):
        envelope = max(size, envelope * float(RELEASE))
        if envelope > CEILING_PA:
            gains[n] = CEILING_PA / envelope
    x = np.clip(x * gains, -CEILING_PA, CEILING_PA)
    return unaided + np.concatenate([np.zeros(FIXED_DELAY), x[:-FIXED_DELAY]])


def play(line, lab, out):
    """Renders one scene and writes what the good ear hears with every device."""
    scene = json.loads(line)
    name = f"{sha256(line.encode())}.wav"
    easycom = lab / "data/easycom/Device_ATFs_v2.h5"
    head = load_head(DEFAULT_HEAD, scene["head_sha256"])
    stems = render.render(scene, lab / "data/dev", head, glasses(easycom), True)
    cached = lab / "cache/scenes" / name.removesuffix(".wav")
    worst = 0.0
    for stem in ["target_ear_good", "target_mic_deaf", "noise_mic_good"]:
        _, before = wavfile.read(cached / f"{stem}.wav")
        worst = max(worst, np.abs(before - stems[stem]).max() / np.abs(before).max())

    scale = 10 ** (-scene["snr_db"] / 20)
    samples = scene["samples"]
    unaided = stems["target_ear_good"] + scale * stems["noise_ear_good"]
    rng = np.random.default_rng(scene["seed"])
    # Each microphone keeps its error and its noise in every layout.
    error = 10 ** (rng.normal(0, MISMATCH_DB, 5) / 20)
    error = error * np.exp(1j * np.radians(rng.normal(0, MISMATCH_DEG, 5)))
    hiss = SELF_NOISE_PA * rng.standard_normal((5, samples))
    target = spectra(stems["target_mics"]) * error[:, None, None]
    noise = spectra(scale * stems["noise_mics"] + hiss) * error[:, None, None]

    def write(device, output, gain_db=GAIN_DB):
        output = output * 10 ** (gain_db / 20)
        ear = aided(unaided, output).astype(np.float32)
        (out / device).mkdir(parents=True, exist_ok=True)
        wavfile.write(out / device / name, FS, ear)

    where = order(scene["deaf_side"])
    # O2 as crosim has it, to compare with its own output.
    one = where["deaf"]
    plain = [
        spectra(stems["target_mics"][one]),
        spectra(scale * stems["noise_mics"][one]),
    ]
    write("mask_1_deaf_side", sound(ideal_mask(*plain), samples))
    for layout, names in LAYOUTS.items():
        mics = tuple(where[n] for n in names)
        wanted, rest = target[list(mics)], noise[list(mics)]
        weights = wiener(wanted, rest)
        parts = through(weights, wanted), through(weights, rest)
        write(f"beam_{layout}", sound(sum(parts), samples))
        write(f"mask_{layout}", sound(ideal_mask(*parts), samples))
        fixed = through(front_beam(easycom, mics), wanted + rest)
        write(f"front_{layout}", sound(fixed, samples))
        write(f"front_quieter_{layout}", sound(fixed, samples), QUIETER_DB)
    return worst


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("lab", type=Path, help="open_cros_lab with data/ and cache/")
    parser.add_argument("out", type=Path)
    parser.add_argument("--split", default="rank")
    parser.add_argument("--per-template", type=int, default=18)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()

    lines = (args.lab / f"cache/{args.split}.jsonl").read_text().splitlines()
    lines = [x for x in lines if json.loads(x)["index"] < args.per_template]
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "scenes.jsonl").write_text("".join(f"{x}\n" for x in lines))
    with ProcessPoolExecutor(args.jobs) as pool:
        jobs = [pool.submit(play, x, args.lab.resolve(), args.out) for x in lines]
        worst = max(job.result() for job in jobs)
    print(f"{len(lines)} scenes; largest difference from the cached stems: {worst:.1e}")


if __name__ == "__main__":
    main()
