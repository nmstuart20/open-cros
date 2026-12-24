# /// script
# requires-python = "==3.13.*"
# dependencies = ["numpy", "openai-whisper==20250625", "scipy", "torch"]
# ///
"""How probable a speech recognizer finds the words that were really said (SPEC §7.5).

    uv run --script confidence.py ../cache/rank.jsonl ../cache/runs/rank/b6_second \\
        --clean ../cache/runs/rank/recognized_clean.json

`evaluator.py` runs this in its last stage. Counting the words that Whisper gets right is
too coarse to compare two similar programs: most small changes flip no word. This reads the
clean transcript to Whisper word by word, and takes the probability it gave to each next
piece of a word. The mean over a scene, from 0 to 1, goes to `whisper.json` in the run's
folder. The clean transcript is Whisper's own, as in `recognize.py`.
"""

import argparse
import hashlib
import json
from pathlib import Path

from recognize import Whisper, transcripts

BATCH = 16


def mean_probabilities(logits, texts, first):
    """For each text, the mean probability of its tokens. The one at `n` was predicted at
    `first + n`."""
    means = []
    for scene, text in zip(logits, texts, strict=True):
        steps = scene[first : first + len(text)].softmax(-1)
        means.append(float(sum(step[token] for step, token in zip(steps, text))))
        means[-1] /= len(text)
    return means


def confidence(recognizer, paths, clean):
    """By scene. Zero where the clean speech has no words, with and without a device."""
    torch, model = recognizer.torch, recognizer.model
    tokenizer = recognizer.whisper.tokenizer.get_tokenizer(multilingual=False)
    start = list(tokenizer.sot_sequence_including_notimestamps)
    texts = {
        scene: tokenizer.encode(" " + " ".join(clean[scene]))
        for scene in paths
        if clean[scene]
    }
    found = dict.fromkeys(paths, 0.0)
    scenes = list(texts)
    for at in range(0, len(scenes), BATCH):
        batch = scenes[at : at + BATCH]
        longest = max(len(texts[scene]) for scene in batch)
        tokens = [
            start + texts[scene] + [tokenizer.eot] * (longest - len(texts[scene]))
            for scene in batch
        ]
        sound = torch.stack([recognizer.spectrogram(paths[scene]) for scene in batch])
        with torch.no_grad():
            logits = model(sound, torch.tensor(tokens, device=model.device))
        means = mean_probabilities(
            logits.float().cpu(), [texts[scene] for scene in batch], len(start) - 1
        )
        found |= dict(zip(batch, means, strict=True))
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scenes", type=Path)
    parser.add_argument("run", type=Path, help="holds what the good ear hears")
    parser.add_argument("--clean", type=Path, required=True, help="made if missing")
    parser.add_argument("--cache", type=Path, default=Path("../cache/scenes"))
    args = parser.parse_args()

    lines = args.scenes.read_text().splitlines()
    scenes = [hashlib.sha256(line.encode()).hexdigest() for line in lines]
    recognizer = Whisper()
    clean = transcripts(
        recognizer, {s: args.cache / s / "ref.wav" for s in scenes}, args.clean
    )
    found = confidence(recognizer, {s: args.run / f"{s}.wav" for s in scenes}, clean)
    (args.run / "whisper.json").write_text(json.dumps(found, indent=0) + "\n")
    print(f"{sum(found.values()) / len(found):.4f}")


if __name__ == "__main__":
    main()
