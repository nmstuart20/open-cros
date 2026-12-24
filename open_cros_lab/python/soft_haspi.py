"""An approximation of HASPI v2 for normal hearing that a network can be trained on.

HASPI itself runs one sample at a time and has no gradient. Here the ear model's filters
are applied to spectra, whole batches at once. The approximations are:

- the ear's filters, which widen with the level in each band, are blends of a few fixed
  widths;
- pauses in the clean speech are flattened, not cut out.

Everything after the ear model is the original, neural networks included. Only for
training: every reported score comes from the real HASPI in `score.py`.
"""

from functools import lru_cache

import numpy as np
import torch
from clarity.evaluator.haspi import eb
from clarity.evaluator.haspi.ip import get_neural_net
from scipy.signal import butter, freqz, group_delay

from network import FS
from render import P_REF

CHANNELS = 32
# HASPI works at 24 kHz and keeps every ninth sample of its envelopes. It designs its
# modulation filters as if that were 2560 Hz.
HASPI_FS = 24_000
ENVELOPE_FS = HASPI_FS / 9
ASSUMED_FS = 2560.0
STEP = 6  # the same in samples at 16 kHz
BASES = 6
SILENCE_DB = 2.5
KNEE_DB, CEILING_DB = 30.0, 100.0
# HASPI shifts each band by up to this much, to where it fits the clean speech best.
MOST_SHIFT_S = 0.1
# The filters start to widen at the first of these levels, and reach the width of the
# control path's 50 dB later. Louder bands than the last one don't occur.
WIDENING_DB = np.arange(50.0, 91.0, 10.0)
MODULATIONS_HZ = np.array([2, 6, 10, 16, 25, 40, 64, 100, 160, 256])


def gammatone(hz, erb, width):
    """Response of HASPI's filter `hz` away from its center."""
    a = np.exp(-2 * np.pi / HASPI_FS * width * erb * 1.019)
    b = [1, 4 * a, 4 * a * a]
    a = [1, -4 * a, 6 * a**2, -4 * a**3, a**4]
    gain = 2 * sum(a) / sum(b)
    turn = 2 * np.pi * hz / HASPI_FS
    return gain * freqz(b, a, worN=turn)[1], group_delay((b, a), w=[0.0])[1][0]


def adaptation(hz):
    """Response of the nerve, which overshoots when a sound starts."""
    impulse = np.zeros(HASPI_FS)
    # On a pedestal, because the original cuts off everything below 0.
    impulse[HASPI_FS // 2 :] = 100.0
    impulse[HASPI_FS // 2] += 1.0
    flat = np.where(np.arange(HASPI_FS) >= HASPI_FS // 2, 100.0, 0.0)
    ones = np.ones(HASPI_FS)
    response = (
        eb.inner_hair_cell_adaptation(impulse, ones, 2, HASPI_FS)[0]
        - eb.inner_hair_cell_adaptation(flat, ones, 2, HASPI_FS)[0]
    )[HASPI_FS // 2 :]
    return freqz(response, worN=2 * np.pi * hz / HASPI_FS)[1]


class SoftHaspi:
    """For sounds of one length."""

    def __init__(self, samples, device):
        self.size = -(-samples // (2 * STEP)) * 2 * STEP
        self.points = self.size // STEP
        spacing = FS / self.size
        to = {"device": device}

        centers = eb.center_frequency(CHANNELS)
        erb = 24.7 + centers / 9.26449
        _, control_width, *_ = eb.loss_parameters(np.full(6, 100), centers)
        offsets = np.arange(-(self.points // 2), self.points - self.points // 2)
        middle = np.round(centers / spacing).astype(int)
        bins = middle[:, None] + offsets
        valid = (bins >= 0) & (bins <= self.size // 2)
        bins = np.where(valid, bins, 0)

        hz = bins * spacing
        w = 2 * np.pi * hz.ravel() / HASPI_FS
        outer = freqz(*butter(1, 5000 / 12_000), worN=w)[1]
        outer = outer * freqz(*butter(2, 350 / 12_000, "high"), worN=w)[1]
        outer = outer.reshape(hz.shape) * valid
        narrow, wide, delays = [], [], []
        for n in range(CHANNELS):
            away = hz[n] - centers[n]
            widths = 1 + (WIDENING_DB - 50) / 50 * (control_width[n] - 1)
            found = [gammatone(away, erb[n], width) for width in widths]
            narrow.append([response for response, _ in found])
            delays.append(found[0][1])
            wide.append(gammatone(away, erb[n], control_width[n])[0])

        def spectrum(response):
            # Zero offset first, as `ifft` expects, and scaled for the lower rate.
            shifted = np.fft.ifftshift(response, axes=-1) / STEP
            return torch.tensor(shifted, dtype=torch.complex64, **to)

        self.bins = torch.tensor(np.fft.ifftshift(bins, axes=-1), **to)
        self.narrow = spectrum(np.array(narrow) * outer[:, None])
        self.wide = spectrum(np.array(wide) * outer)

        _, _, _, ratio, _ = eb.loss_parameters(np.zeros(6), centers)
        self.slope = torch.tensor(1 - 1 / ratio, dtype=torch.float32, **to)[:, None]

        hz = np.arange(self.points // 2 + 1) * spacing
        w = 2 * np.pi * hz / HASPI_FS
        self.smooth = torch.tensor(
            freqz(*butter(1, 800 / 12_000), worN=w)[1], dtype=torch.complex64, **to
        )
        half = 0.5 * (1 - np.cos(2 * np.pi * np.arange(1, 27) / 53))
        low_pass = np.concatenate([half, half[::-1]])
        after = freqz(low_pass / low_pass.sum(), worN=w)[1]
        after = after * np.exp(1j * w * 26)
        self.adapt = torch.tensor(adaptation(hz), dtype=torch.complex64, **to)
        late = np.round(max(delays)) - np.round(delays)
        after = after * np.exp(-1j * w * late[:, None])
        self.after = torch.tensor(after, dtype=torch.complex64, **to)

        k = np.arange(CHANNELS)
        bases = np.cos(np.arange(BASES)[:, None] * np.pi * k / (CHANNELS - 1))
        bases = bases / np.sqrt((bases**2).sum(-1, keepdims=True))
        self.bases = torch.tensor(bases[1:], dtype=torch.float32, **to)
        self.modulations = torch.tensor(
            self._modulation_powers(), dtype=torch.float32, **to
        )
        _, hidden, out, self.norm = get_neural_net()
        self.hidden = torch.tensor(np.array(hidden), dtype=torch.float32, **to)
        self.out = torch.tensor(np.array(out), dtype=torch.float32, **to)

    def _modulation_powers(self):
        """(bin, filter) power responses of the modulation filters. Correlations need no
        more, and can then be summed over the spectrum."""
        w = 2 * np.pi * np.arange(self.points // 2 + 1) / self.points
        powers = []
        for k, hz in enumerate(MODULATIONS_HZ):
            seconds = 0.24 if k < 2 else 0.24 * MODULATIONS_HZ[2] / hz
            taps = np.hanning(2 * int(seconds * ASSUMED_FS / 2) + 1)
            taps /= taps.sum()
            if k:
                n = np.arange(len(taps)) - len(taps) // 2
                taps = 2 * taps * np.cos(2 * np.pi * n * hz / ASSUMED_FS)
            powers.append(np.abs(freqz(taps, worN=w)[1]) ** 2)
        powers = np.array(powers).T
        # Each side of the spectrum counts, except at its ends.
        powers[1:-1] *= 2
        powers[0] = 0
        return powers

    def compressed(self, sound):
        """Envelope in each channel after the inner ear has compressed it."""
        spectrum = torch.fft.rfft(sound, self.size)[..., self.bins]

        def envelope(filters):
            z = torch.fft.ifft(spectrum * filters)
            return torch.sqrt(z.real**2 + z.imag**2 + 1e-16)

        control = envelope(self.wide)
        level = 20 * torch.log10(control / P_REF)
        level = level.clamp(KNEE_DB, CEILING_DB)
        gain = 10 ** (-(level - KNEE_DB) * self.slope / 20)
        gain = torch.fft.irfft(torch.fft.rfft(gain) * self.smooth, self.points)
        return envelope(self._widened(control)) * gain.clamp(min=1e-3)

    @torch.no_grad()
    def _widened(self, control):
        """The filters for the mean level in each channel."""
        level = 20 * torch.log10(control.square().mean(-1).sqrt() / P_REF)
        place = (level - WIDENING_DB[0]) / (WIDENING_DB[1] - WIDENING_DB[0])
        place = place.clamp(0, len(WIDENING_DB) - 1.001)
        below = place.floor().long()
        share = (place - below)[..., None]
        channel = torch.arange(CHANNELS, device=control.device)
        filters = self.narrow[channel, below]
        return filters + share * (self.narrow[channel, below + 1] - filters)

    @torch.no_grad()
    def shift(self, clean, heard):
        """How much later each channel of `heard` fits `clean` best, in points."""
        # Twice as long, so that the end doesn't wrap around to the start.
        size = 2 * self.points
        both = torch.fft.rfft(clean, size).conj() * torch.fft.rfft(heard, size)
        fit = torch.fft.irfft(both, size)
        most = round(MOST_SHIFT_S * ENVELOPE_FS)
        fit = torch.cat([fit[..., -most:], fit[..., : most + 1]], dim=-1)
        return fit.argmax(-1) - most

    def nerve(self, compressed, shift=None):
        """(..., channel, time) in dB above threshold, at HASPI's rate."""
        level = (20 * torch.log10(compressed / P_REF)).clamp(min=0.0)
        if shift is not None:
            now = torch.arange(self.points, device=level.device) + shift[..., None]
            exists = (now >= 0) & (now < self.points)
            level = level.gather(-1, now.clamp(0, self.points - 1)) * exists
        level = torch.fft.rfft(level) * self.adapt
        level = torch.fft.irfft(level, self.points).clamp(min=0.0)
        return torch.fft.irfft(torch.fft.rfft(level) * self.after, self.points)

    def reference(self, ref):
        """What `score` needs of the clean speech."""
        compressed = self.compressed(ref)
        level = self.nerve(compressed)
        loudness = 20 * torch.log10((10 ** (level / 20)).mean(-2, keepdim=True))
        talking = (loudness > SILENCE_DB).float()
        return self._shapes(level, talking), talking, compressed

    def _shapes(self, level, talking):
        """Spectra of how the outline over all bands moves, pauses flattened."""
        shapes = self.bases @ level
        mean = (shapes * talking).sum(-1, keepdim=True)
        mean = mean / talking.sum(-1, keepdim=True).clamp(min=1.0)
        return torch.fft.rfft((shapes - mean) * talking)

    def features(self, reference, sound):
        clean, talking, compressed = reference
        heard = self.compressed(sound)
        heard = self.nerve(heard, self.shift(compressed, heard))
        heard = self._shapes(heard, talking)
        both = (clean.real * heard.real + clean.imag * heard.imag) @ self.modulations
        clean = (clean.real**2 + clean.imag**2) @ self.modulations
        heard = (heard.real**2 + heard.imag**2) @ self.modulations
        return (both.abs() / torch.sqrt(clean * heard + 1e-12)).mean(-2)

    def score(self, reference, sound):
        """From 0 to 1 for each sound."""
        x = self.features(reference, sound)
        x = torch.cat([torch.ones_like(x[..., :1]), x], dim=-1)
        hidden = torch.sigmoid(torch.einsum("bi,nih->bnh", x, self.hidden))
        hidden = torch.cat([torch.ones_like(hidden[..., :1]), hidden], dim=-1)
        out = torch.sigmoid(torch.einsum("bnh,nho->bn", hidden, self.out))
        return out.mean(-1) / self.norm


@lru_cache(maxsize=4)
def soft_haspi(samples, device):
    return SoftHaspi(samples, device)
