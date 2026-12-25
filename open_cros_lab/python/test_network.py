import os
import subprocess

import numpy as np
import pytest
import torch

from bench import LAB
from network import (
    BANDS,
    BINS,
    FEATURES,
    FRAME,
    FS,
    HIDDEN,
    HOP,
    TAPS,
    Network,
    band_centers,
    band_weights,
    minimum_phase,
    play_through,
    quantize,
)


def noise(seed, *shape):
    return torch.from_numpy(
        np.random.default_rng(seed).normal(size=shape).astype(np.float32)
    )


def network(hidden=HIDDEN):
    """Untrained, but with inputs of a sensible size."""
    torch.manual_seed(0)
    net = Network(hidden)
    net.mean[: 2 * BANDS] = -6.0
    net.scale[:] = 0.7
    return net


@pytest.mark.parametrize(
    ("name", "hidden"), [("b6_network", HIDDEN), ("b7_network", 384)]
)
def test_the_rust_candidate_plays_the_same(tmp_path, name, hidden):
    source = LAB / f"candidates/{name}.rs"
    net = network(hidden)
    weights = tmp_path / f"{name}.weights"
    weights.write_bytes(net.to_bytes())
    net.round_to_file()

    subprocess.run(
        ["cargo", "build", "--release", "--locked", "--quiet"]
        + ["--package", "cros-candidate", "--features", "host"]
        + ["--bin", "candidate-host", "--target-dir", LAB / "target/test-network"],
        cwd=LAB,
        env=os.environ | {"CROS_CANDIDATE": str(source), "CROS_WEIGHTS": str(weights)},
        check=True,
    )
    # Loud and quiet in turn, so that the gains move.
    loud = np.where(np.arange(2 * FS) // 4000 % 2, 0.02, 0.001).astype(np.float32)
    good, deaf = noise(1, 2, 2 * FS) * torch.from_numpy(loud)
    blocks = np.stack([good.reshape(-1, 16), deaf.reshape(-1, 16)], axis=1)
    host = LAB / "target/test-network/release/candidate-host"
    played = subprocess.run([host], input=blocks.tobytes(), stdout=-1, check=True)
    played = np.frombuffer(played.stdout, dtype="<f4")
    with torch.no_grad():
        expected = net(good[None], deaf[None])[0].numpy()
    assert np.abs(expected).max() > 0.01
    assert np.abs(played - expected).max() < 1e-5


def test_later_sound_changes_nothing_earlier():
    net = network()
    good, deaf = noise(2, 2, 1, 4096) * 0.01
    changed = deaf.clone()
    changed[:, 2048:] = 0
    with torch.no_grad():
        before, after = net(good, deaf), net(good, changed)
    assert torch.equal(before[:, :2048], after[:, :2048])
    assert not torch.equal(before, after)


def test_bands_cover_every_bin_once():
    centers = band_centers()
    assert len(centers) == BANDS and (np.diff(centers) >= 1).all()
    assert centers[-1] == BINS - 1
    assert torch.allclose(band_weights().sum(0), torch.ones(BINS))


@pytest.mark.parametrize("gain_db", [-20.0, 6.0])
def test_filters_have_the_gain_they_were_asked_for_and_no_delay(gain_db):
    taps = minimum_phase(torch.full((1, 10, BINS), gain_db))
    x = noise(3, 1, 10 * HOP)
    y = play_through(x, taps)
    # The first hop fades in.
    assert torch.allclose(y[:, HOP:], x[:, HOP:] * 10 ** (gain_db / 20), atol=1e-5)

    # A slope over frequency, which needs more than one tap.
    slope = torch.linspace(-30, 0, BINS)
    response = torch.fft.rfft(minimum_phase(slope), FRAME).abs()
    assert (20 * torch.log10(response) - slope).abs().max() < 1.0
    assert minimum_phase(slope).abs().argmax() < 3 and len(minimum_phase(slope)) == TAPS


def test_weights_survive_rounding():
    matrix = noise(4, 5, FEATURES).numpy()
    scale, steps = quantize(matrix)
    assert np.abs(steps * scale[:, None] - matrix).max() <= scale.max() * 0.501
    net = network()
    net.round_to_file()
    once = net.to_bytes()
    net.round_to_file()
    assert net.to_bytes() == once
