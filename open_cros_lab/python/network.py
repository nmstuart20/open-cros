"""B6: a small network that sets the gain of each frequency band (SPEC §9.6).

Everything the device does is here in PyTorch, so that training sees what the listener
would hear. `candidates/b6_network.rs` does the same in Rust. B7 is this with 384 units, in
`candidates/b7_network.rs`.

Every `HOP` samples, the last `FRAME` samples of both microphones become band levels, and
the network turns those into one gain per band and microphone. Each set of gains becomes
a minimum-phase filter for the sound itself, which adds almost no delay.

The gains only take effect one hop after that sound ends, and fade in over another. So the
device has a whole hop to work them out, and no single block takes much longer than the
others.
"""

import numpy as np
import torch
from torch import nn
from torch.nn import functional

FS = 16_000
HOP = 64  # 4 ms
FRAME = 512  # 32 ms
BINS = FRAME // 2 + 1
TAPS = 128
BANDS = 48
HIDDEN = 112
FEATURES = 4 * BANDS
# Gains the network can choose, in dB. The upper one is the ideal mask's (`crosim oracle`).
LEAST_DB, MOST_DB = -40.0, 12.0


def band_centers(bands=BANDS):
    """In FFT bins: evenly spaced on the ear's own scale (ERB), but at least one apart."""
    scale = 21.4 * np.log10(1 + 0.00437 * FS / FRAME * np.arange(BINS))
    centers = [1.0]
    while len(centers) < bands:
        here = np.interp(centers[-1], np.arange(BINS), scale)
        step = (scale[-1] - here) / (bands - len(centers))
        following = np.interp(here + step, scale, np.arange(BINS))
        centers.append(max(centers[-1] + 1, following))
    return np.round(centers)


def band_weights(bands=BANDS):
    """(band, bin) triangles that add up to 1 in every bin."""
    centers = band_centers(bands)
    eye = np.eye(bands)
    rows = [np.interp(np.arange(BINS), centers, row) for row in eye]
    return torch.tensor(np.array(rows), dtype=torch.float32)


def analysis_window():
    """Rises slowly and falls within one hop, so that the newest sound counts."""
    rise = np.sin(np.pi / 2 * (np.arange(FRAME - HOP) + 0.5) / (FRAME - HOP)) ** 2
    fall = np.cos(np.pi / 2 * (np.arange(HOP) + 0.5) / HOP) ** 2
    return torch.tensor(np.concatenate([rise, fall]), dtype=torch.float32)


def frames(x, length):
    """(..., samples) to (..., hop, length): the sound up to the end of each hop."""
    return functional.pad(x, (length - HOP, 0)).unfold(-1, length, HOP)


def spectra(x):
    return torch.fft.rfft(frames(x, FRAME) * analysis_window().to(x.device))


def minimum_phase(gain_db):
    """(..., bin) gains in dB to filters of `TAPS` taps."""
    cepstrum = torch.fft.irfft(gain_db * (np.log(10) / 20))
    fold = torch.zeros(FRAME, device=gain_db.device)
    fold[0] = fold[FRAME // 2] = 1
    fold[1 : FRAME // 2] = 2
    taps = torch.fft.irfft(torch.exp(torch.fft.rfft(cepstrum * fold)))[..., :TAPS]
    fade = torch.ones(TAPS, device=gain_db.device)
    half = TAPS // 2
    ramp = (torch.arange(half, device=gain_db.device) + 0.5) / half
    fade[half:] = torch.cos(np.pi / 2 * ramp) ** 2
    return taps * fade


def play_through(x, taps):
    """Plays each hop of `x` (..., samples) through its own filter (..., hop, tap),
    moving from the last hop's filter to the new one within the hop."""
    size = 512
    sound = torch.fft.rfft(frames(x, TAPS + HOP - 1), size)
    old = functional.pad(taps, (0, 0, 1, 0))[..., :-1, :]

    def play(taps):
        return torch.fft.irfft(sound * torch.fft.rfft(taps, size), size)[
            ..., TAPS - 1 : TAPS - 1 + HOP
        ]

    share = (torch.arange(HOP, device=x.device) + 1) / HOP
    return (play(old) * (1 - share) + play(taps) * share).flatten(-2)


def features(good, deaf, weights):
    """(..., hop, FEATURES) from the spectra of both microphones, in digital full scale:
    each band's level at either side, and how alike the two sides are, as a complex
    number. For sound from straight ahead that is close to 1."""
    power_good = (good.real**2 + good.imag**2) @ weights.T
    power_deaf = (deaf.real**2 + deaf.imag**2) @ weights.T
    cross = good * deaf.conj()
    scale = 1 / torch.sqrt(power_good * power_deaf + 1e-20)
    return torch.cat(
        [
            torch.log10(power_good + 1e-10),
            torch.log10(power_deaf + 1e-10),
            (cross.real @ weights.T) * scale,
            (cross.imag @ weights.T) * scale,
        ],
        dim=-1,
    )


class Network(nn.Module):
    def __init__(self, hidden=HIDDEN):
        super().__init__()
        self.register_buffer("weights", band_weights())
        # From the training data, so that every input is around 0 and of size 1.
        self.register_buffer("mean", torch.zeros(FEATURES))
        self.register_buffer("scale", torch.ones(FEATURES))
        self.enter = nn.Linear(FEATURES, hidden)
        self.memory = nn.GRU(hidden, hidden, batch_first=True)
        self.leave = nn.Linear(hidden, 2 * BANDS)

    def features(self, good, deaf):
        """From the sound before each hop, so the first one hears only silence."""
        good, deaf = (functional.pad(x, (HOP, -HOP)) for x in (good, deaf))
        return features(spectra(good), spectra(deaf), self.weights)

    def gains_db(self, good, deaf):
        """(batch, hop, side, band); side 0 is good."""
        x = (self.features(good, deaf) - self.mean) * self.scale
        x = self.memory(functional.relu(self.enter(x)))[0]
        gain = LEAST_DB + (MOST_DB - LEAST_DB) * torch.sigmoid(self.leave(x))
        return gain.unflatten(-1, (2, BANDS))

    def forward(self, good, deaf):
        """What the device plays for (batch, samples) from both microphones. The length
        must be a multiple of `HOP`."""
        taps = minimum_phase(self.gains_db(good, deaf) @ self.weights)
        # The first hop is for working out the first gains.
        taps = functional.pad(taps, (0, 0, 0, 0, 1, -1))
        played = play_through(good, taps[:, :, 0]) + play_through(deaf, taps[:, :, 1])
        return played.clamp(-1.0, 1.0)

    def layers(self):
        """Every matrix and vector in the order of the weights file."""
        memory = self.memory
        return [
            self.mean,
            self.scale,
            self.enter.weight,
            self.enter.bias,
            memory.weight_ih_l0,
            memory.bias_ih_l0,
            memory.weight_hh_l0,
            memory.bias_hh_l0,
            self.leave.weight,
            self.leave.bias,
        ]

    def to_bytes(self):
        """The weights file. A vector is stored as little-endian f32. A matrix is one f32
        scale for each row, then its values in units of that, as i8, row by row."""
        parts = []
        for layer in self.layers():
            values = layer.detach().cpu().numpy().astype("<f4")
            if values.ndim == 2:
                scale, steps = quantize(values)
                parts += [scale.astype("<f4").tobytes(), steps.tobytes()]
            else:
                parts.append(values.tobytes())
        return b"".join(parts)

    @torch.no_grad()
    def round_to_file(self):
        """Makes this network exactly what the weights file holds."""
        for layer in self.layers():
            if layer.ndim == 2:
                scale, steps = quantize(layer.cpu().numpy().astype("<f4"))
                layer.copy_(torch.from_numpy(scale[:, None] * steps))


def quantize(matrix):
    scale = np.maximum(np.abs(matrix).max(axis=1) / 127, 1e-12).astype(np.float32)
    return scale, np.round(matrix / scale[:, None]).astype(np.int8)
