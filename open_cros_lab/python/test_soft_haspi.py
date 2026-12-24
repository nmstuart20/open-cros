import numpy as np
import pytest
import torch
from scipy.signal import butter, sosfilt

from network import FS
from score import haspi
from soft_haspi import SoftHaspi

SAMPLES = 2 * FS


def voice(seed):
    """Not speech, but noise whose bands come and go like syllables do, at 65 dB SPL."""
    rng = np.random.default_rng(seed)
    total = np.zeros(SAMPLES)
    for low in [150, 400, 900, 1800, 3500]:
        band = butter(2, [low, 2 * low], "bandpass", fs=FS, output="sos")
        slow = butter(2, 6.0, fs=FS, output="sos")
        loudness = sosfilt(slow, rng.normal(size=SAMPLES)) * 40
        total += sosfilt(band, rng.normal(size=SAMPLES)) * np.exp(loudness) / low**0.5
    return total * 0.0356 / np.sqrt(np.mean(total**2))


@pytest.fixture(scope="module")
def sounds():
    """Clean ones, and the same with more and more of another voice."""
    clean = np.stack([voice(seed) for seed in range(3)])
    other = np.stack([voice(seed) for seed in range(10, 13)])
    return clean, [clean + 10 ** (-snr / 20) * other for snr in (30, 6, 0, -6, -15)]


def test_close_to_haspi(sounds):
    clean, heard = sounds
    soft = SoftHaspi(SAMPLES, "cpu")
    tensor = lambda x: torch.from_numpy(x.astype(np.float32))
    reference = soft.reference(tensor(clean))
    approximate = np.concatenate(
        [soft.score(reference, tensor(x)).numpy() for x in heard]
    )
    exact = [haspi(c, y, 0) for x in heard for c, y in zip(clean, x, strict=True)]
    assert max(exact) > 0.9 and min(exact) < 0.2
    assert np.corrcoef(approximate, exact)[0, 1] > 0.93
    assert np.abs(approximate - exact).mean() < 0.12


def test_has_a_gradient_that_leads_to_a_higher_score(sounds):
    clean, heard = sounds
    soft = SoftHaspi(SAMPLES, "cpu")
    reference = soft.reference(torch.from_numpy(clean.astype(np.float32)))
    sound = torch.from_numpy(heard[2].astype(np.float32)).requires_grad_()
    before = soft.score(reference, sound)
    before.sum().backward()
    assert torch.isfinite(sound.grad).all()
    step = 0.03 * sound.detach().norm() / sound.grad.norm()
    after = soft.score(reference, sound.detach() + step * sound.grad)
    assert (after > before.detach()).all()
