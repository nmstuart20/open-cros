"""Turn LibriSpeech dev-clean into the development recordings and catalog.

    uv run import_librispeech.py path/to/LibriSpeech ../data/dev

Every talker belongs to one split, and within a split to either the target speech
or the babble. The same input always gives the same files.
"""

import argparse
from pathlib import Path

import numpy as np
import soundfile
from scipy.io import wavfile

FS = 16_000
TALKERS = {"screen": 8, "select": 8, "rank": 24}
UTTERANCES_PER_TALKER = 20
MIN_UTTERANCE_S = 4.0

BABBLE_TALKERS = 4
VOICES_PER_TALKER = 2
BABBLE_S = 60
BABBLES_PER_GROUP = 4
BABBLE_RMS = 0.05


def read(path):
    audio, fs = soundfile.read(path, dtype="float64")
    assert fs == FS and audio.ndim == 1, path
    return audio


def write(path, audio):
    assert np.abs(audio).max() < 1.0, f"{path} would clip"
    path.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(path, FS, np.round(audio * 32767).astype(np.int16))


def talkers_by_sex(root):
    """Alternates F and M so that every group of talkers is balanced."""
    found = {"F": [], "M": []}
    for line in (root / "SPEAKERS.TXT").read_text().splitlines():
        if line.startswith(";"):
            continue
        talker, sex, subset, *_ = (field.strip() for field in line.split("|"))
        if subset == "dev-clean":
            found[sex].append(talker)
    pairs = zip(sorted(found["F"], key=int), sorted(found["M"], key=int), strict=True)
    return [talker for pair in pairs for talker in pair]


def utterances(root, talker):
    return sorted((root / "dev-clean" / talker).glob("*/*.flac"))


def babble(root, talkers):
    """Yields recordings of several talkers, two voices each, all equally loud."""
    streams = [np.concatenate([read(p) for p in utterances(root, t)]) for t in talkers]
    length = BABBLE_S * FS
    for take in range(BABBLES_PER_GROUP):
        mix = np.zeros(length)
        for stream in streams:
            for voice in range(VOICES_PER_TALKER):
                # Wraps around if a talker has too little speech.
                start = (take * VOICES_PER_TALKER + voice) * length
                part = np.take(stream, np.arange(start, start + length), mode="wrap")
                mix += part / np.sqrt(np.mean(part**2))
        yield mix * BABBLE_RMS / np.sqrt(np.mean(mix**2))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("librispeech", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()

    talkers = talkers_by_sex(args.librispeech)
    assert len(talkers) == sum(TALKERS.values())
    entries = []

    def add(name, kind, groups, split, audio):
        write(args.out / name, audio)
        groups = ", ".join(f'"librispeech-{g}"' for g in groups)
        entries.append(
            f'[[source]]\npath = "{name}"\nkind = "{kind}"\n'
            f'groups = [{groups}]\nsplit = "{split}"\n'
        )

    for split, count in TALKERS.items():
        mine, talkers = talkers[:count], talkers[count:]
        speech, noise = mine[: count // 2], mine[count // 2 :]
        for talker in speech:
            long = (p for p in utterances(args.librispeech, talker))
            long = [p for p in long if soundfile.info(p).duration >= MIN_UTTERANCE_S]
            for path in long[:UTTERANCES_PER_TALKER]:
                name = f"speech/{path.stem}.wav"
                add(name, "speech", [talker], split, read(path))
        for i in range(0, len(noise), BABBLE_TALKERS):
            group = noise[i : i + BABBLE_TALKERS]
            for take, audio in enumerate(babble(args.librispeech, group)):
                name = f"babble/{split}-{i // BABBLE_TALKERS}-{take}.wav"
                add(name, "babble", group, split, audio)
        print(f"{split}: {len(speech)} target talkers, {len(noise)} babble talkers")

    (args.out / "sources.toml").write_text("\n".join(entries))


if __name__ == "__main__":
    main()
