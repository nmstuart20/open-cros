# /// script
# requires-python = "==3.13.*"
# dependencies = ["numpy", "openai-whisper==20250625", "scipy"]
# ///
"""Count the words a speech recognizer gets right with each device (SPEC §7.5).

    uv run --script recognize.py ../cache/screen.jsonl ../cache/runs/screen \\
        unaided b6_network o2_ideal_mask

The first run is the one that others are compared with. A check on HASPI by something no
program here was tuned or trained on. The recognizer is Whisper, which runs on this
computer after downloading its model (460 MB) once. Its own transcript of the clean
speech counts as the truth, because scenes start and end in the middle of sentences.

`words.py` runs this for the rule that a program must get at least as many words right as
B6. Has its own environment, so scoring doesn't depend on it. The transcripts are kept in
`recognized.json` in each run's folder.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

import numpy as np

MODEL = "small.en"
FS = 16_000
LEVEL_RMS = 0.05
RESAMPLES = 10_000


def errors(truth, heard):
    """Fewest words to change, add or leave out, but never more than there are."""
    row = list(range(len(heard) + 1))
    for i, word in enumerate(truth, 1):
        last, row = row, [i]
        for j, other in enumerate(heard, 1):
            row.append(min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (word != other)))
    return min(row[-1], len(truth))


def words(text):
    return re.sub(r"[^a-z' ]", "", text.lower().replace("-", " ")).split()


class Recognizer:
    def __init__(self):
        import torch
        import whisper

        self.whisper, self.torch = whisper, torch
        gpu = "mps" if torch.backends.mps.is_available() else "cpu"
        self.model = whisper.load_model(
            MODEL, device="cuda" if torch.cuda.is_available() else gpu
        )

    def __call__(self, path):
        from scipy.io import wavfile

        fs, audio = wavfile.read(path)
        assert fs == FS, path
        audio = audio * (LEVEL_RMS / np.sqrt(np.mean(np.square(audio))))
        audio = self.torch.from_numpy(audio.astype(np.float32))
        sound = self.whisper.log_mel_spectrogram(self.whisper.pad_or_trim(audio))
        options = self.whisper.DecodingOptions(
            language="en", without_timestamps=True, fp16=False, temperature=0.0
        )
        return words(
            self.whisper.decode(self.model, sound.to(self.model.device), options).text
        )


def transcripts(recognizer, paths, store):
    """Words in each file by scene. Files that have not changed are not heard again."""
    known = json.loads(store.read_text()) if store.exists() else {}
    found = {}
    for scene, path in paths.items():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        entry = known.get(scene, {})
        if entry.get("sha256") != digest:
            entry = {"sha256": digest, "words": recognizer(path)}
        found[scene] = entry
    store.write_text(json.dumps(found, indent=0) + "\n")
    return {scene: entry["words"] for scene, entry in found.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scenes", type=Path)
    parser.add_argument("folder", type=Path, help="holds the runs")
    parser.add_argument("runs", nargs="+")
    parser.add_argument("--cache", type=Path, default=Path("../cache/scenes"))
    parser.add_argument("--json", type=Path, help="also write the counts to this file")
    args = parser.parse_args()

    lines = args.scenes.read_text().splitlines()
    strata = {
        hashlib.sha256(line.encode()).hexdigest(): json.loads(line)["stratum"]
        for line in lines
    }
    recognizer = Recognizer()
    clean = transcripts(
        recognizer,
        {scene: args.cache / scene / "ref.wav" for scene in strata},
        args.folder / "recognized_clean.json",
    )
    total = np.array([len(clean[scene]) for scene in strata])
    wrong = {}
    for run in args.runs:
        paths = {scene: args.folder / run / f"{scene}.wav" for scene in strata}
        heard = transcripts(recognizer, paths, args.folder / run / "recognized.json")
        wrong[run] = np.array([errors(clean[s], heard[s]) for s in strata])

    # Whole scenes are drawn again, because the words in one share their fate.
    picks = np.random.default_rng(0).integers(len(total), size=(RESAMPLES, len(total)))
    names = sorted(set(strata.values()))
    of_stratum = np.array(list(strata.values()))
    print(f"{len(total)} scenes, {total.sum()} words\n")
    print(f"| Run | Words right | Change | 95% interval | {' | '.join(names)} |")
    print("|" + " --- |" * (4 + len(names)))
    counts = {}
    for run in args.runs:
        fewer = wrong[args.runs[0]] - wrong[run]
        low, high = np.percentile(
            100 * fewer[picks].sum(1) / total[picks].sum(1), [2.5, 97.5]
        )
        counts[run] = {
            "words": int(total.sum()),
            "right": int(total.sum() - wrong[run].sum()),
            "change_points": [low, high],
        }
        cells = [
            f"{100 * fewer[of_stratum == s].sum() / total[of_stratum == s].sum():+.0f}"
            for s in names
        ]
        print(
            f"| {run} | {100 * (1 - wrong[run].sum() / total.sum()):.1f}% "
            f"| {100 * fewer.sum() / total.sum():+.1f} | {low:+.1f} to {high:+.1f} "
            f"| {' | '.join(cells)} |"
        )
    if args.json:
        args.json.write_text(json.dumps(counts, indent=1) + "\n")


if __name__ == "__main__":
    main()
