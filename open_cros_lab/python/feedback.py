"""The way back from the speaker to the microphones (SPEC §5.4), for `crosim` and training.

    uv run feedback.py ../assets/feedback_placeholder.json

Writes the placeholder that is used until the glasses are measured. It treats the speaker's
hole as a point in free air, so sound only gets weaker with distance. The distances are
estimates from photos of the glasses. A real frame shields some microphones, and a hand near
the ear sends more sound back, so this is a guess in both directions.

A measured path goes in a file of the same form, with `"measured": true`. Then whistling
programs are rejected and not only reported. Each response is the pressure at a microphone,
as filter taps at 16 kHz, for an impulse of 1 at the ear. The first tap is the moment at
which the ear hears it.
"""

import argparse
import json
from pathlib import Path

import numpy as np

from render import FS, LAB, SPEED_OF_SOUND

PLACEHOLDER = LAB / "assets/feedback_placeholder.json"
# As in `cros_abi::Block`.
MICS = ["good", "deaf", "good_rear", "deaf_rear", "center"]

EAR_MM = 35.0
DISTANCE_MM = {
    "good_rear": 15.0,  # GLASSES.md, "Where the microphones go"
    "good": 43.0,
    "center": 100.0,
    "deaf": 180.0,
    "deaf_rear": 180.0,
}
# Sound has to bend around the head to get to the other side.
SHADOW_DB = {"deaf": 6.0, "deaf_rear": 6.0}


def placeholder():
    responses = {}
    for name in MICS:
        distance = DISTANCE_MM[name]
        gain = EAR_MM / distance * 10 ** (-SHADOW_DB.get(name, 0.0) / 20)
        # To the nearest sample (21 mm). None is a whole sample ahead of the ear.
        after = max(0, round((distance - EAR_MM) / 1000 / SPEED_OF_SOUND * FS))
        responses[name] = [0.0] * after + [round(gain, 4)]
    return {
        "about": "Assumed, not measured: a point source in free air, distances from photos",
        "measured": False,
        "sample_rate": FS,
        "responses": responses,
    }


def load(path=PLACEHOLDER):
    """(microphone, tap), in the order of `MICS`."""
    path = json.loads(Path(path).read_text())
    if path["sample_rate"] != FS:
        raise ValueError(f"the feedback path is not at {FS} Hz")
    taps = [path["responses"][name] for name in MICS]
    longest = max(map(len, taps))
    return np.array([np.pad(t, (0, longest - len(t))) for t in taps], dtype=np.float32)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.write_text(json.dumps(placeholder(), indent=1) + "\n")
    gains = 20 * np.log10(np.abs(np.fft.rfft(load(args.out), 512)[:, 32]))
    for name, gain in zip(MICS, gains, strict=True):
        print(f"{name}: {gain:+.1f} dB at 1 kHz, against the ear")


if __name__ == "__main__":
    main()
