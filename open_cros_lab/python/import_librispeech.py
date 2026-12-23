"""Turn LibriSpeech dev-clean into the development recordings and catalog.

    uv run import_librispeech.py path/to/LibriSpeech ../data/dev

Every talker belongs to one split, and within a split to either the target speech
or the babble. The babble talkers are also saved one at a time, as rivals who compete
with the target (SPEC §4.6). The same input always gives the same files.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import librosa
import numpy as np
import soundfile
from scipy.io import wavfile

FS = 16_000
TALKERS = {"screen": 8, "select": 8, "rank": 24}
UTTERANCES_PER_TALKER = 20
MIN_UTTERANCE_S = 4.0
# The longest scene is 10 s, and a rival talks all the way through it.
MIN_RIVAL_S = 10.0
PITCH_UTTERANCES = 6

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


def long_utterances(root, talker, at_least_s):
    paths = utterances(root, talker)
    long = [p for p in paths if soundfile.info(p).duration >= at_least_s]
    return long[:UTTERANCES_PER_TALKER]


def pitch_hz(root, talker):
    """Median pitch of a voice, from the first few seconds of several utterances."""
    voiced = []
    for path in long_utterances(root, talker, MIN_UTTERANCE_S)[:PITCH_UTTERANCES]:
        audio = read(path)[: round(MIN_UTTERANCE_S * FS)]
        pitch, is_voiced, _ = librosa.pyin(audio, fmin=60, fmax=400, sr=FS)
        voiced.append(pitch[is_voiced])
    return round(float(np.median(np.concatenate(voiced))), 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("librispeech", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()

    talkers = talkers_by_sex(args.librispeech)
    assert len(talkers) == sum(TALKERS.values())
    entries = []

    with ProcessPoolExecutor() as pool:
        roots = [args.librispeech] * len(talkers)
        pitches = dict(zip(talkers, pool.map(pitch_hz, roots, talkers), strict=True))

    def add(name, kind, groups, split, audio, pitch=None):
        write(args.out / name, audio)
        groups = ", ".join(f'"librispeech-{g}"' for g in groups)
        entries.append(
            f'[[source]]\npath = "{name}"\nkind = "{kind}"\n'
            f'groups = [{groups}]\nsplit = "{split}"\n'
            + (f"pitch_hz = {pitch}\n" if pitch else "")
        )

    for split, count in TALKERS.items():
        mine, talkers = talkers[:count], talkers[count:]
        speech, noise = mine[: count // 2], mine[count // 2 :]
        for talker in speech:
            for path in long_utterances(args.librispeech, talker, MIN_UTTERANCE_S):
                name = f"speech/{path.stem}.wav"
                add(name, "speech", [talker], split, read(path), pitches[talker])
        for i in range(0, len(noise), BABBLE_TALKERS):
            group = noise[i : i + BABBLE_TALKERS]
            for take, audio in enumerate(babble(args.librispeech, group)):
                name = f"babble/{split}-{i // BABBLE_TALKERS}-{take}.wav"
                add(name, "babble", group, split, audio)
        for talker in noise:
            for path in long_utterances(args.librispeech, talker, MIN_RIVAL_S):
                name = f"rival/{path.stem}.wav"
                add(name, "rival", [talker], split, read(path), pitches[talker])
        print(f"{split}: {len(speech)} target talkers, {len(noise)} babble talkers")

    (args.out / "sources.toml").write_text("\n".join(entries))


if __name__ == "__main__":
    main()
