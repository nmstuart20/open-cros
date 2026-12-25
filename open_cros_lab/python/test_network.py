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
    FIVE_HIDDEN,
    FRAME,
    FS,
    HIDDEN,
    HOP,
    TAPS,
    FiveNetwork,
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


def network(hidden=HIDDEN, kind=Network):
    """Untrained, but with inputs of a sensible size."""
    torch.manual_seed(0)
    net = kind(hidden)
    net.mean[: net.mics * BANDS] = -6.0
    net.scale[:] = 0.7
    if kind is FiveNetwork:
        # Beams that mix everything, some of it upside down.
        net.beams.data += 0.2 * torch.randn_like(net.beams)
    return net


@pytest.mark.parametrize(
    ("name", "hidden", "kind"),
    [
        ("b6_network", HIDDEN, Network),
        ("b7_network", 384, Network),
        ("b8_network", FIVE_HIDDEN, FiveNetwork),
    ],
)
def test_the_rust_candidate_plays_the_same(tmp_path, name, hidden, kind):
    source = LAB / f"candidates/{name}.rs"
    net = network(hidden, kind)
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
    mics = noise(1, 5, 2 * FS) * torch.from_numpy(loud)
    blocks = mics.reshape(5, -1, 16).transpose(0, 1).numpy()
    host = LAB / "target/test-network/release/candidate-host"
    played = subprocess.run([host], input=blocks.tobytes(), stdout=-1, check=True)
    played = np.frombuffer(played.stdout, dtype="<f4")
    with torch.no_grad():
        expected = net(mics[None])[0].numpy()
    assert np.abs(expected).max() > 0.01
    assert np.abs(played - expected).max() < 1e-5


@pytest.mark.parametrize("kind", [Network, FiveNetwork])
def test_later_sound_changes_nothing_earlier(kind):
    net = network(kind=kind)
    mics = noise(2, 1, 5, 4096) * 0.01
    changed = mics.clone()
    changed[:, 1:, 2048:] = 0
    with torch.no_grad():
        before, after = net(mics), net(changed)
    assert torch.equal(before[:, :2048], after[:, :2048])
    assert not torch.equal(before, after)


@pytest.mark.parametrize("kind", [Network, FiveNetwork])
def test_the_gain_from_each_microphone(kind):
    """What the loop gain in training is worked out from, against a tone played through."""
    net = network(kind=kind)
    bin, size = 40, 4096
    with torch.no_grad():
        taps = net.filters(noise(5, 1, 5, size) * 0.01)[:, 20:21].repeat(
            1, size // HOP, 1, 1
        )
        for mic in range(net.mics):
            mics = torch.zeros(1, 5, size)
            mics[0, mic] = 0.01 * torch.cos(
                2 * np.pi * bin / FRAME * torch.arange(size)
            )
            level = net.play(mics, taps)[0, 1024:].square().mean().sqrt()
            gain = net.gain_from_each(taps)[0, 0, mic, bin]
            assert level / (0.01 / np.sqrt(2)) == pytest.approx(float(gain), rel=1e-3)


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
