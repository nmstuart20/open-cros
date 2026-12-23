"""Score what the good ear hears, from `crosim run` or `crosim unaided` (SPEC §7).

    uv run score.py ../cache/runs/unaided ../cache/runs/b2

Writes `scores.json` into each folder. Ears that were already scored with the same
settings are not scored again.
"""

import argparse
import hashlib
import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

# One thread per process, set before NumPy loads: scenes already run side by side.
for variable in ["OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[variable] = "1"

import numpy as np
from clarity.evaluator.haspi import eb, ebm, haspi_v2
from clarity.utils.audiogram import Audiogram
from pystoi import stoi
from scipy.io import wavfile
from scipy.signal import oaconvolve

# Raise this whenever the same audio would get a different score.
SCORER_VERSION = 1

FS = 16_000
METRICS = ["stoi", "haspi"]
# The level at which HASPI's RMS of 1.0 means 1 pascal, so that levels are real.
PASCAL_DB_SPL = 20 * np.log10(1 / 20e-6)
AUDIOGRAM_HZ = [250, 500, 1000, 2000, 4000, 6000]
NORMAL_HEARING = [0.0] * len(AUDIOGRAM_HZ)


def known_alignment(reference, processed):
    """Replaces HASPI's `input_align`, which shifts `processed` to wherever it
    correlates best with the reference. In noise that is often tens of milliseconds
    off, which scores the wrong part of the speech. render.py has already lined up
    the reference, so there is no delay to find.

    The rest is the original: allow 2 ms at 24 kHz for dispersion, then drop the
    silence around the reference.
    """
    early = 48
    processed = np.concatenate([np.zeros(early), processed[:-early]])
    loud = np.flatnonzero(np.abs(reference) > 0.001 * np.abs(reference).max())
    keep = slice(loud[0], loud[-1] + 1)
    return reference[keep], processed[keep]


def fast_convolve2d(x, column, mode):
    """Same result as `convolve2d`, which takes over half of HASPI's time."""
    return oaconvolve(x, column, mode, axes=0)


eb.input_align = known_alignment
ebm.convolve2d = fast_convolve2d


def haspi(ref, ear, seed, audiogram=NORMAL_HEARING):
    # HASPI draws its internal noise from NumPy's global generator.
    np.random.seed(seed)
    levels = Audiogram(levels=np.array(audiogram), frequencies=np.array(AUDIOGRAM_HZ))
    return float(haspi_v2(ref, FS, ear, FS, levels, level1=PASCAL_DB_SPL)[0])


def score(ref, ear, seed, metrics, audiogram=NORMAL_HEARING):
    scores = {}
    if "stoi" in metrics:
        scores["stoi"] = float(stoi(ref, ear, FS))
    if "haspi" in metrics:
        scores["haspi"] = haspi(ref, ear, seed, audiogram)
    if not np.isfinite(list(scores.values())).all():
        raise ValueError(f"no usable score: {scores}")
    return scores


def read(path):
    fs, audio = wavfile.read(path)
    if fs != FS or audio.dtype != np.float32 or audio.ndim != 1:
        raise ValueError(f"{path} is not mono float32 at {FS} Hz")
    return audio.astype(np.float64)


def score_file(ear_path, scene, metrics, audiogram):
    seed = json.loads((scene / "scene.json").read_text())["seed"]
    return score(read(scene / "ref.wav"), read(ear_path), seed, metrics, audiogram)


def score_runs(runs, cache, metrics, audiogram, jobs):
    """Returns how many ears had to be scored."""
    settings = {"version": SCORER_VERSION, "audiogram": audiogram}
    results = {}
    jobs_by_ear = {}
    with ProcessPoolExecutor(jobs) as pool:
        for run in runs:
            path = run / "scores.json"
            old = json.loads(path.read_text()) if path.exists() else {}
            old = old["scenes"] if old.get("settings") == settings else {}
            results[run] = {}
            for ear in sorted(run.glob("*.wav")):
                ear_hash = hashlib.sha256(ear.read_bytes()).hexdigest()
                entry = old.get(ear.stem, {})
                if entry.get("ear_sha256") != ear_hash:
                    entry = {"ear_sha256": ear_hash}
                results[run][ear.stem] = entry
                missing = [m for m in metrics if m not in entry]
                # Runs often share an ear: a silent device equals no device.
                key = (ear.stem, ear_hash, *missing)
                if missing and key not in jobs_by_ear:
                    scene = cache / ear.stem
                    jobs_by_ear[key] = pool.submit(
                        score_file, ear, scene, missing, audiogram
                    )
                if missing:
                    entry["job"] = jobs_by_ear[key]
        for run, scenes in results.items():
            for entry in scenes.values():
                if job := entry.pop("job", None):
                    entry.update(job.result())
            text = json.dumps({"settings": settings, "scenes": scenes}, indent=1)
            (run / "scores.json").write_text(text + "\n")
    return len(jobs_by_ear)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", type=Path, nargs="+")
    parser.add_argument("--cache", type=Path, default=Path("../cache/scenes"))
    parser.add_argument("--metrics", nargs="+", choices=METRICS, default=METRICS)
    parser.add_argument(
        "--audiogram",
        type=Path,
        help=f"JSON list of hearing loss in dB at {AUDIOGRAM_HZ} Hz. Default: normal "
        "hearing. Name it *.audiogram.json to keep it out of git.",
    )
    parser.add_argument("--jobs", type=int, default=max(1, os.cpu_count() - 2))
    args = parser.parse_args()

    audiogram = NORMAL_HEARING
    if args.audiogram:
        audiogram = [float(x) for x in json.loads(args.audiogram.read_text())]
        if len(audiogram) != len(AUDIOGRAM_HZ):
            parser.error(f"the audiogram needs {len(AUDIOGRAM_HZ)} values")
    scored = score_runs(args.runs, args.cache, args.metrics, audiogram, args.jobs)
    print(f"{scored} scored, the rest reused")


if __name__ == "__main__":
    main()
