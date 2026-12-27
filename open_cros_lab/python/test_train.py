import json

import numpy as np
import pytest
import torch
from scipy.io import wavfile
from scipy.signal import butter, sosfreqz

import render
import train
from feedback import MICS, PLACEHOLDER, load
from import_easycom import write_sofa
from network import FS, FiveNetwork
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


def test_training_hears_five_microphones_as_rendered(sources, monkeypatch, tmp_path):
    """Each microphone at its own place in the batch, in the order of `cros_abi::Block`."""
    monkeypatch.setattr(train, "SAMPLES", FS)
    head = render.Head(HEAD)
    x, y, z = head.directions.T
    left, right = (head.irs[:, side] for side in range(2))
    irs = np.stack([left, right, 0.5 * left, 2 * right, left - right], axis=1)
    mics = tmp_path / "five.sofa"
    azimuth, colatitude = np.arctan2(y, x) % (2 * np.pi), np.arccos(z)
    write_sofa(mics, irs, azimuth, colatitude, FS, {})
    # Loud, so that the microphones' own noise hides nothing.
    s = scene(sources, target=-50.0, noise=[90.0], target_level_db_spl=80.0)
    s["mics_sha256"] = render.sha256(mics.read_bytes())

    parts = []
    found = scene_responses(json.dumps(s), HEAD, mics)
    placed_at = zip(placed_sources(s), found, strict=True)
    for i, (source, (response, arrival)) in enumerate(placed_at):
        audio = wavfile.read(sources / source["path"])[1].astype(np.float32) / 32768
        audio = np.pad(audio, (train.BEFORE, 0))[source["start_sample"] :]
        audio = audio[: train.BEFORE + FS]
        part = train.in_room(audio, response, arrival, source.get("span"))
        parts.append(part | {"is_target": i == 0, "level_db": 0.0})
    levels = {"target_db": s["target_level_db_spl"], "snr_db": s["snr_db"]}
    _, _, heard = train.mix(train.stack([levels | {"sources": parts}], 1))

    stems = render.render(s, sources, head, render.Head(mics))
    gain = 10 ** (-s["snr_db"] / 20)
    for channel, name in zip(heard[0], MICS, strict=True):
        expected = stems[f"target_mic_{name}"] + gain * stems[f"noise_mic_{name}"]
        error = np.abs(channel.numpy() * train.FULL_SCALE_PA - expected).max()
        assert error < 0.02 * np.abs(expected).max(), name


class Amplifier:
    """Plays one microphone, `gain` times as loud, in place of a network."""

    def __init__(self, mic, gain):
        self.mic, self.gain = MICS.index(mic), gain

    def __call__(self, mics):
        return self.gain * mics[:, self.mic]

    def gain_from_each(self, taps):
        gains = torch.zeros(1, 1, len(MICS), 257)
        gains[:, :, self.mic] = self.gain
        return gains


def test_the_device_is_heard_by_the_microphones(monkeypatch):
    monkeypatch.setattr(train, "SAMPLES", FS)
    loop = train.Loop(PLACEHOLDER, "cpu")
    path = load(PLACEHOLDER)
    room = noise(8, 4, len(MICS), FS) * 1e-4
    heard = loop.heard(Amplifier("deaf", 1.0), room, seed=3)
    added = heard - room
    ratio = (
        added.square().mean(-1).sqrt() / room[:, 1].square().mean(-1).sqrt()[:, None]
    )
    strength = np.abs(path).max(-1)
    # In proportion to the path, and with none of it in a share of the scenes.
    for scene_ratio in ratio.numpy():
        if scene_ratio.max() > 1e-6:
            found = scene_ratio / scene_ratio[0]
            np.testing.assert_allclose(found, strength / strength[0], rtol=0.05)
    assert (ratio.amax(-1) > 1e-3).any()
    # Nothing comes back before the device and the air allow it.
    assert added[..., : train.FIXED_DELAY].abs().max() < 1e-7


def test_whistling_costs_only_above_the_margin():
    loop = train.Loop(PLACEHOLDER, "cpu")
    # The rear one on the speaker's side gets the speaker 7.4 dB louder than the ear.
    path_db = 20 * np.log10(np.abs(load(PLACEHOLDER)).max(-1))[MICS.index("good_rear")]
    for gain_db in (-20.0, -10.0, 0.0):
        found = loop.excess_db(Amplifier("good_rear", 10 ** (gain_db / 20)), None)
        expected = max(0.0, path_db + gain_db + train.LOOP_MARGIN_DB)
        assert float(found) == pytest.approx(expected, abs=0.1)


def test_a_five_microphone_network_learns_with_the_loop(monkeypatch):
    """Every part of the goal has a gradient, and the beams get one too."""
    monkeypatch.setattr(train, "SAMPLES", FS)
    network = FiveNetwork(16)
    loop = train.Loop(PLACEHOLDER, "cpu")
    room = noise(9, 2, len(MICS), FS) * 1e-3
    taps = network.filters(loop.heard(network, room, seed=1))
    network.play(room, taps).square().mean().backward()
    assert network.beams.grad.abs().sum() > 0
    assert all(p.grad is not None for p in network.parameters())
