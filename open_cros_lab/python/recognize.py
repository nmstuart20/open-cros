# /// script
# requires-python = "==3.13.*"
# dependencies = [
#     "librosa",
#     "numpy",
#     "openai-whisper==20250625",
#     "scipy",
#     "torch",
#     "transformers==5.27.1",
# ]
# ///
"""Count the words a speech recognizer gets right with each device (SPEC §7.5).

    uv run --script recognize.py ../cache/screen.jsonl ../cache/runs/screen \\
        unaided b6_network o2_ideal_mask --recognizer parakeet

The first run is the one that others are compared with. Two recognizers can listen, both on
this computer after downloading their model once:

- `whisper` (460 MB). Evolution aims at this one too (`confidence.py`), so for evolved
  programs it is no longer an independent check.
- `parakeet` (2.3 GB, by NVIDIA, CC-BY-4.0) is built and trained differently. No program
  here is tuned, trained or evolved on it, and it must stay that way. `words.py` runs it for
  the rule that a program must get at least as many words right as B6.

The recognizer's own transcript of the clean speech counts as the truth, because scenes
start and end in the middle of sentences. Transcripts are kept in each run's folder.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

import numpy as np

WHISPER = "small.en"
PARAKEET = "nvidia/parakeet-ctc-0.6b"
PARAKEET_REVISION = "ad09ba1cc62743fbc9814de5d2016fca9096485a"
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


def read(path):
    """Always at the same level, so that only what is heard counts."""
    from scipy.io import wavfile

    fs, audio = wavfile.read(path)
    assert fs == FS, path
    audio = audio * (LEVEL_RMS / np.sqrt(np.mean(np.square(audio))))
    return audio.astype(np.float32)


def device(torch):
    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else "cpu"


class Whisper:
    def __init__(self):
        import torch
        import whisper

        self.whisper, self.torch = whisper, torch
        self.model = whisper.load_model(WHISPER, device=device(torch)).eval()

    def spectrogram(self, path):
        audio = self.whisper.pad_or_trim(self.torch.from_numpy(read(path)))
        return self.whisper.log_mel_spectrogram(audio).to(self.model.device)

    def __call__(self, path):
        options = self.whisper.DecodingOptions(
            language="en", without_timestamps=True, fp16=False, temperature=0.0
        )
        sound = self.spectrogram(path)
        return words(self.whisper.decode(self.model, sound, options).text)


class Parakeet:
    def __init__(self):
        import torch
        from transformers import AutoModelForCTC, AutoProcessor

        self.torch = torch
        place = {"revision": PARAKEET_REVISION}
        self.processor = AutoProcessor.from_pretrained(PARAKEET, **place)
        model = AutoModelForCTC.from_pretrained(PARAKEET, dtype=torch.float32, **place)
        self.model = model.to(device(torch)).eval()

    def __call__(self, path):
        sound = self.processor(read(path), sampling_rate=FS, return_tensors="pt")
        with self.torch.no_grad():
            logits = self.model(**sound.to(self.model.device)).logits[0]
        # The best token of each step, once per stretch, without the blanks in between.
        tokens = self.torch.unique_consecutive(logits.argmax(-1)).tolist()
        blank = self.model.config.pad_token_id
        return words(self.processor.tokenizer.decode([t for t in tokens if t != blank]))


# And where each keeps its transcripts, because those of one mean nothing to the other.
RECOGNIZERS = {
    "whisper": (Whisper, "recognized"),
    "parakeet": (Parakeet, "recognized_parakeet"),
}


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
    parser.add_argument("--recognizer", choices=RECOGNIZERS, default="whisper")
    parser.add_argument("--json", type=Path, help="also write the counts to this file")
    args = parser.parse_args()

    lines = args.scenes.read_text().splitlines()
    strata = {
        hashlib.sha256(line.encode()).hexdigest(): json.loads(line)["stratum"]
        for line in lines
    }
    recognizer, store = RECOGNIZERS[args.recognizer]
    recognizer = recognizer()
    clean = transcripts(
        recognizer,
        {scene: args.cache / scene / "ref.wav" for scene in strata},
        args.folder / f"{store}_clean.json",
    )
    total = np.array([len(clean[scene]) for scene in strata])
    wrong = {}
    for run in args.runs:
        paths = {scene: args.folder / run / f"{scene}.wav" for scene in strata}
        heard = transcripts(recognizer, paths, args.folder / run / f"{store}.json")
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
