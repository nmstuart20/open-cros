import json

import numpy as np
import pytest
import torch
from scipy.io import wavfile
from scipy.signal import butter, sosfreqz

import render
import train
from network import FS
from responses import placed_sources, scene_responses
from test_render import HEAD, placed, scene


def noise(seed, *shape):
    return torch.from_numpy(
        np.random.default_rng(seed).normal(size=shape).astype(np.float32)
    )


@pytest.fixture(scope="module")
def sources(tmp_path_factory):
    root = tmp_path_factory.mktemp("sources")
    for seed, name in enumerate(["speech", "babble"]):
        audio = np.random.default_rng(seed).normal(0, 3000, 4 * FS)
        wavfile.write(root / f"{name}.wav", FS, audio.astype(np.int16))
    return root


@pytest.mark.parametrize("turns", [False, True])
def test_training_scenes_sound_like_rendered_ones(sources, monkeypatch, turns):
    monkeypatch.setattr(train, "SAMPLES", FS)
    s = scene(sources, noise=[90.0, -120.0], snr_db=-3.0, target_level_db_spl=62.0)
    s["noise"][1]["level_db"] = -10.0
    if turns:
        s["target"]["span"] = [0, 6000]
        s["more_targets"] = [placed(sources, "speech", 20.0) | {"span": [6000, FS]}]

    parts = []
    found = scene_responses(json.dumps(s), HEAD, HEAD)
    talkers = 2 if turns else 1
    for i, (source, (response, arrival)) in enumerate(
        zip(placed_sources(s), found, strict=True)
    ):
        audio = wavfile.read(sources / source["path"])[1].astype(np.float32) / 32768
        # A turn starts at `start_sample`, and anything else is already going on.
        start = source["start_sample"] - source.get("span", [0])[0]
        audio = np.pad(audio, (train.BEFORE, 0))[start:][: train.BEFORE + FS]
        parts.append(
            train.in_room(audio, response, arrival, source.get("span"))
            | {"is_target": i < talkers, "level_db": source.get("level_db", 0.0)}
        )
    levels = {"target_db": s["target_level_db_spl"], "snr_db": s["snr_db"]}
    ref, ear, microphones = train.mix(train.stack([levels | {"sources": parts}], 1))

    head = render.Head(HEAD)
    stems = render.render(s, sources, head, head)
    gain = 10 ** (-s["snr_db"] / 20)

    def error(x, expected):
        return np.abs(x.numpy() - expected).max() / np.abs(expected).max()

    assert error(ref[0], stems["ref"]) < 1e-4
    assert (
        error(ear[0], stems["target_ear_good"] + gain * stems["noise_ear_good"]) < 1e-4
    )
    for side, name in enumerate(["mic_good", "mic_deaf"]):
        expected = stems[f"target_{name}"] + gain * stems[f"noise_{name}"]
        # These also have the microphones' own noise.
        assert error(microphones[0, side] * train.FULL_SCALE_PA, expected) < 0.02


def test_training_uses_the_same_speaker_and_limiter():
    sections = [
        butter(2, 200, "highpass", fs=FS, output="sos"),
        butter(2, 7000, fs=FS, output="sos"),
    ]
    _, expected = sosfreqz(
        np.concatenate(sections), worN=np.arange(513) * 2 * np.pi / 1024
    )
    assert np.abs(train.speaker_response(1024).numpy() - expected).max() < 1e-6

    x = noise(5, 1, 20_000) * 0.5
    level, expected = 0.0, []
    for sample in x[0].tolist():
        level = max(abs(sample), level * np.exp(-1 / train.RELEASE_SAMPLES))
        expected.append(sample * min(1.0, train.CEILING_PA / level))
    assert np.abs(train.limit(x)[0].numpy() - expected).max() < 1e-4


def test_match_is_best_for_the_speech_itself():
    speech = noise(6, 2, train.SAMPLES) * (
        1 + torch.sin(torch.arange(train.SAMPLES) * 2 * np.pi * 4 / FS)
    )
    clean = train.match(speech, speech * 3)
    noisy = train.match(speech, speech + noise(7, 2, train.SAMPLES))
    assert torch.allclose(clean, torch.ones(2), atol=1e-3)
    assert (noisy < 0.9).all()
