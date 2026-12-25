"""Render scene manifests from `crosim gen` into cached stems (SPEC §5).

    uv run render.py ../cache/screen.jsonl --sources ../data/dev/sources.toml

Writes `{target,noise}_{ear_good,mic_good,mic_deaf}.wav` and `ref.wav` to
`<cache>/<scene hash>/`, all float32 in pascals. A response file with five microphones
adds `mic_good_rear`, `mic_deaf_rear` and `mic_center`. The noise stems are stored at 0 dB
SNR, so the mixer applies `10 ** (-snr_db / 20)`. Levels and SNR are set at the center
of the head with the head absent, reverberation included.
"""

import argparse
import hashlib
import json
import os
import shutil
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np
import pyroomacoustics as pra
from pyroomacoustics import libroom
from pyroomacoustics.directivities import MeasuredDirectivityFile
from scipy.io import wavfile
from scipy.signal import butter, fftconvolve, resample_poly, sosfilt
from scipy.spatial import KDTree

# Must match RENDERER_VERSION in crates/crosim/src/scene.rs. Raise both whenever
# the same manifest would produce different audio.
RENDERER_VERSION = 2

FS = 16_000
P_REF = 20e-6  # pascals at 0 dB SPL
FADE = FS // 100  # 10 ms, at each end of a turn
SPEED_OF_SOUND = pra.constants.get("c")
FRAC_DELAY = pra.constants.get("frac_delay_length")
LUT_GRANULARITY = pra.constants.get("sinc_lut_granularity")

# Every simulated reflection is positive, so together they build up a boom near 0 Hz
# that a real room doesn't have. The head file holds nothing useful this low either.
HIGH_PASS = butter(4, 80.0, "highpass", fs=FS, output="sos")

LAB = Path(__file__).parent.parent
DEFAULT_HEAD = LAB / "assets/mit_kemar_normal_pinna.sofa"
DEFAULT_MICS = LAB / "data/glasses.sofa"  # from import_easycom.py


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def rms(x):
    return np.sqrt(np.mean(np.square(x)))


class Head:
    """Responses at points on a head, for each measured direction: its ears, or the
    microphones of a pair of glasses. The listener faces +x.

    The points are left and right, then maybe left rear, right rear and center."""

    def __init__(self, path):
        sofa = MeasuredDirectivityFile(path, fs=None)
        # (direction, point, sample); point 0 is left. test_render.py checks that.
        irs = sofa.impulse_responses.astype(np.float64)
        # Each pair by itself, so that it sounds the same whatever else is in the file.
        pairs = [irs[:, i : i + 2].copy() for i in range(0, irs.shape[1], 2)]
        fs = int(sofa.fs)
        self.irs = np.concatenate([equalize(pair, fs) for pair in pairs], axis=1)
        azimuth, colatitude, _ = sofa.source_locs
        self.directions = unit_vectors(azimuth, colatitude)
        self._tree = KDTree(self.directions)

    def nearest(self, directions):
        return self._tree.query(directions)[1]


@lru_cache(maxsize=2)
def load_head(path, expected_sha256):
    if sha256(Path(path).read_bytes()) != expected_sha256:
        raise ValueError(f"{path} is not the response file the scene was made with")
    return Head(path)


def unit_vectors(azimuth, colatitude):
    x = np.cos(azimuth) * np.sin(colatitude)
    y = np.sin(azimuth) * np.sin(colatitude)
    return np.stack([x, y, np.cos(colatitude)], axis=-1)


def equalize(irs, fs):
    """Resamples (direction, side, sample) responses to `FS` and makes their average
    over all directions flat."""
    # Resampled here because the package's choice of resampler depends on what else
    # is installed.
    ratio = np.gcd(FS, fs)
    irs = resample_poly(irs, FS // ratio, fs // ratio, axis=-1)
    return fftconvolve(irs, diffuse_field_eq(irs)[None, None], axes=-1)


def diffuse_field_eq(irs, n_fft=4096, taps=256):
    """Filter that makes the response averaged over all directions flat.

    The raw measurements include the test loudspeaker and the ear canal, and have
    no absolute level. Neither belongs in a microphone on a pair of glasses. What
    remains is the difference between directions and ears, with an average of 0 dB.
    """
    power = np.mean(np.abs(np.fft.rfft(irs, n_fft)) ** 2, axis=(0, 1))
    freq = np.fft.rfftfreq(n_fft, 1 / FS)
    # The measurement holds little outside this band, so don't amplify it there.
    low, high = np.searchsorted(freq, [100.0, 7500.0])
    power[:low], power[high:] = power[low], power[high]

    # Minimum phase, through the real cepstrum, so it adds no pre-echo.
    cepstrum = np.fft.irfft(-0.5 * np.log(power), n_fft)
    cepstrum[1 : n_fft // 2] *= 2
    cepstrum[n_fft // 2 + 1 :] = 0
    return np.fft.irfft(np.exp(np.fft.rfft(cepstrum)), n_fft)[:taps]


def room_responses(head, room_m, absorption, max_order, listener, source, longest_s):
    """Impulse responses from one source to each point of `head`, `[left, right]` for
    ears, and then to the center of the head.

    Also returns the arrival time of the direct sound at each point, in samples.

    Equal to Pyroomacoustics with a measured directivity on each side, apart from the
    high-pass filter, but sums all
    reflections that share a head direction before applying that direction's
    response. That makes the hundreds of thousands of reflections in a reverberant
    room affordable. test_render.py compares the two.
    """
    room = pra.ShoeBox(
        room_m, fs=FS, materials=pra.Material(absorption), max_order=max_order
    )
    room.add_source(source)
    room.add_microphone(listener)
    room.image_source_model()
    images = room.sources[0].images - np.asarray(listener)[:, None]
    distance = np.linalg.norm(images, axis=0)
    keep = distance <= longest_s * SPEED_OF_SOUND
    images, distance = images[:, keep], distance[keep]
    gain = room.sources[0].damping[0, keep] / distance
    direction = head.nearest((images / distance).T)

    # `rir_builder` needs room for half of its interpolation filter before time 0.
    lead = FRAC_DELAY // 2
    delay_s = distance / SPEED_OF_SOUND + lead / FS
    n_train = int(delay_s.max() * FS) + FRAC_DELAY
    n_ir = head.irs.shape[-1]
    n_fft = 2 ** int(np.ceil(np.log2(n_train + n_ir)))
    points = head.irs.shape[1]
    spectrum = np.zeros((points + 1, n_fft // 2 + 1), dtype=np.complex128)

    by_direction = np.argsort(direction, kind="stable")
    used, starts = np.unique(direction[by_direction], return_index=True)
    for d, group in zip(used, np.split(by_direction, starts[1:]), strict=True):
        train = np.zeros(n_train, dtype=np.float32)
        libroom.rir_builder(
            train,
            delay_s[group].astype(np.float32),
            gain[group].astype(np.float32),
            FS,
            FRAC_DELAY,
            LUT_GRANULARITY,
            1,  # one thread, so the sum always runs in the same order
        )
        train = np.fft.rfft(train, n_fft)
        spectrum[:points] += train * np.fft.rfft(head.irs[d], n_fft, axis=-1)
        spectrum[points] += train

    responses = np.fft.irfft(spectrum, n_fft)[:, lead : n_train + n_ir]
    responses = sosfilt(HIGH_PASS, responses)
    direct = np.argmin(distance)
    onset = np.argmax(np.abs(head.irs[direction[direct]]), axis=-1)
    arrival = np.round(distance[direct] / SPEED_OF_SOUND * FS).astype(int) + onset
    return responses, arrival


def one_turn(audio, placed, samples):
    """The part of a recording that is heard in the scene when its talker has only one
    turn, `placed["span"]`, with short fades so that it doesn't click."""
    begin, end = placed["span"]
    turn = np.zeros(samples)
    start = placed["start_sample"]
    turn[begin:end] = audio[start : start + end - begin]
    fade = np.sin(np.linspace(0, np.pi / 2, FADE)) ** 2
    turn[begin : begin + FADE] *= fade
    turn[end - FADE : end] *= fade[::-1]
    return turn


def read_source(root, placed):
    data = (root / placed["path"]).read_bytes()
    if sha256(data) != placed["sha256"]:
        raise ValueError(f"{placed['path']} has changed since the scene was made")
    _, audio = wavfile.read(root / placed["path"])
    if np.issubdtype(audio.dtype, np.integer):
        return audio / -float(np.iinfo(audio.dtype).min)
    return audio.astype(np.float64)


def places(deaf_side, points):
    """Where each microphone is among the points of a `Head`, by the names that
    `cros_abi::Block` has for them."""
    deaf, good = (0, 1) if deaf_side == "left" else (1, 0)
    where = {"good": good, "deaf": deaf}
    if points == 5:
        where |= {"good_rear": 2 + good, "deaf_rear": 2 + deaf, "center": 4}
    elif points != 2:
        raise ValueError(f"expected 2 or 5 microphones, not {points}")
    return where


def render(scene, root, head, mics):
    """Returns the stems of one scene as a dict of arrays. `head` is what the ears
    hear and `mics` what the microphones do."""
    samples = scene["samples"]
    absorption, max_order = pra.inverse_sabine(scene["rt60_s"], scene["room_m"])

    def play(placed):
        """Sound at the ears as `[left, right, center]` and at the microphones, with
        the talk before the scene starts still ringing in the room. Also returns the
        dry sound, delayed to line up with the direct sound at the good ear."""
        audio = read_source(root, placed)
        start = placed["start_sample"]
        if "span" in placed:
            audio, start = one_turn(audio, placed, samples), 0

        def heard_by(responses):
            before = min(start, responses.shape[-1])
            dry = audio[start - before : start + samples]
            wet = fftconvolve(dry[None], responses, axes=-1)
            return wet[:, before : before + samples]

        room = (scene["room_m"], absorption, max_order, scene["listener_m"])
        place = {"source": placed["position_m"], "longest_s": scene["rt60_s"]}
        responses, arrival = room_responses(head, *room, **place)
        at_ears = heard_by(responses)
        at_mics = at_ears
        if mics is not head:
            at_mics = heard_by(room_responses(mics, *room, **place)[0])

        first = start - arrival[good]
        dry = np.zeros(samples)
        dry[max(0, -first) :] = audio[max(0, first) : first + samples]
        return at_ears, at_mics, dry

    pressure = P_REF * 10 ** (scene["target_level_db_spl"] / 20)
    points = mics.irs.shape[1]
    where = places(scene["deaf_side"], points)
    good, center = where["good"], 2

    # Levels are set at the center of the head, so they don't depend on `mics`. Each
    # talker has the target level during their own turns.
    target, target_at_mics = np.zeros((3, samples)), np.zeros((points + 1, samples))
    ref = np.zeros(samples)
    for placed in [scene["target"], *scene.get("more_targets", [])]:
        at_ears, at_mics, dry = play(placed)
        talking = slice(*placed.get("span", [0, samples]))
        gain = pressure / rms(at_ears[center, talking])
        target += at_ears * gain
        target_at_mics += at_mics * gain
        ref += dry * (pressure / rms(dry[talking]))

    noise, noise_at_mics = np.zeros((3, samples)), np.zeros((points + 1, samples))
    for placed in scene["noise"]:
        at_ears, at_mics, _ = play(placed)
        level = rms(at_ears[center]) / 10 ** (placed.get("level_db", 0.0) / 20)
        noise += at_ears / level
        noise_at_mics += at_mics / level
    gain = pressure / rms(noise[center])
    noise, noise_at_mics = noise * gain, noise_at_mics * gain

    stems = {"ref": ref, "target_ear_good": target[good], "noise_ear_good": noise[good]}
    for name, point in where.items():
        stems[f"target_mic_{name}"] = target_at_mics[point]
        stems[f"noise_mic_{name}"] = noise_at_mics[point]
    if not all(np.isfinite(stem).all() for stem in stems.values()):
        raise ValueError("a recording is silent where the scene uses it")
    return stems


def render_to_cache(line, root, head_path, mics_path, cache):
    """Renders one manifest line unless it is cached. Returns whether it ran."""
    scene = json.loads(line)
    if scene["renderer_version"] != RENDERER_VERSION:
        raise ValueError(
            f"scene needs renderer {scene['renderer_version']}, "
            f"this is {RENDERER_VERSION}"
        )
    scene_hash = sha256(line.encode())
    final = cache / scene_hash
    if final.exists():
        return False

    head = load_head(head_path, scene["head_sha256"])
    mics = head
    if scene["mics_sha256"] != scene["head_sha256"]:
        mics = load_head(mics_path, scene["mics_sha256"])
    stems = render(scene, root, head, mics)
    # Renamed into place at the end, so a folder that exists is always complete.
    partial = cache / f".{scene_hash}.{os.getpid()}"
    partial.mkdir(parents=True)
    try:
        for name, stem in stems.items():
            # Not soundfile: it writes the time into float WAV files.
            wavfile.write(partial / f"{name}.wav", FS, stem.astype(np.float32))
        (partial / "scene.json").write_text(line)
        partial.rename(final)
    finally:
        shutil.rmtree(partial, ignore_errors=True)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scenes", type=Path, help="manifests from `crosim gen`")
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--head", type=Path, default=DEFAULT_HEAD)
    parser.add_argument("--mics", type=Path, default=DEFAULT_MICS)
    parser.add_argument("--cache", type=Path, default=Path("../cache/scenes"))
    # Each job can need about 1 GB in a small, reverberant room.
    parser.add_argument("--jobs", type=int, default=max(1, os.cpu_count() // 2))
    args = parser.parse_args()

    lines = args.scenes.read_text().splitlines()
    with ProcessPoolExecutor(args.jobs) as pool:
        jobs = [
            pool.submit(
                render_to_cache,
                line,
                args.sources.parent,
                args.head,
                args.mics,
                args.cache,
            )
            for line in lines
        ]
        rendered = sum(job.result() for job in jobs)
    print(f"{rendered} rendered, {len(lines) - rendered} already cached")


if __name__ == "__main__":
    main()
