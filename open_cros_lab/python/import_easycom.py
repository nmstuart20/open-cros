"""Turn EasyCom's measured glasses responses into the microphone model (SPEC §5.1).

    uv run import_easycom.py path/to/Device_ATFs_v2.h5 ../data/glasses.sofa

EasyCom measured four microphones on a glasses frame and one in each ear of a dummy
head, from 1,020 directions. Three of them are close to where ours are planned
(GLASSES.md): the left temple one just behind the hinge, the right temple one further back,
and the one at the front, in the center. The missing side of either pair is a mirror image
of the other. The same input always gives the same file.
"""

import argparse
from pathlib import Path

import netCDF4
import numpy as np
from scipy.signal import resample_poly

from render import DEFAULT_HEAD, FS, Head, equalize, sha256, unit_vectors

EASYCOM_SHA256 = "84c5de7ac54e5351e0dcd6afc2637622f7da090e73097b916f8d19a7565757fd"
# Channels, counted from 0.
LEFT_TEMPLE, FRONT_CENTER, RIGHT_REAR, LEFT_EAR = 0, 1, 3, 4


def read_easycom(path):
    """Responses as (direction, channel, sample), directions in radians, and rate."""
    with netCDF4.Dataset(path) as file:
        irs = np.asarray(file["IR"][:]).transpose(1, 2, 0)
        azimuth, colatitude = (np.ravel(file[name][:]) for name in ["Phi", "Theta"])
        return (
            irs,
            azimuth,
            colatitude,
            round(float(np.ravel(file["SamplingFreq_Hz"])[0])),
        )


def mirrored(irs, azimuth, colatitude):
    """What the same microphone would pick up on the other side of the head."""

    def key(azimuth, colatitude):
        degrees = np.degrees([azimuth % (2 * np.pi), colatitude])
        return tuple(np.round(degrees).astype(int) % 360)

    index = {
        key(a, c): i for i, (a, c) in enumerate(zip(azimuth, colatitude, strict=True))
    }
    return irs[[index[key(-a, c)] for a, c in zip(azimuth, colatitude, strict=True)]]


def arrival_s(irs):
    """When each response peaks, finer than one sample. `irs` is at `FS`."""
    up = 16
    return np.argmax(np.abs(resample_poly(irs, up, 1, axis=-1)), axis=-1) / (up * FS)


def lag_behind(head, ear_irs, directions, fs):
    """How much later sound reaches this left ear than `head`'s left ear, in seconds.

    Uses only directions that face the ear, where the first peak is the direct sound.
    """
    facing = directions[:, 1] > 0.5
    ours = arrival_s(equalize(ear_irs[:, None], fs)[facing, 0])
    theirs = arrival_s(head.irs[head.nearest(directions[facing]), 0])
    return ours - theirs


def write_sofa(path, irs, azimuth, colatitude, fs, about):
    """Writes (direction, point, sample) responses, in the order of `render.Head`."""
    count, points, samples = irs.shape
    if colatitude.max() <= np.pi / 2:
        # Pyroomacoustics would then take the elevations for colatitudes.
        raise ValueError("at least one direction must be below the horizon")
    with netCDF4.Dataset(path, "w") as file:
        file.setncatts(
            {
                "Conventions": "SOFA",
                "Version": "1.0",
                "SOFAConventions": "SimpleFreeFieldHRIR",
                "SOFAConventionsVersion": "1.0",
                "DataType": "FIR",
                "RoomType": "free field",
                # Fixed, so that the same input gives the same file.
                "DateCreated": "2026-12-23 00:00:00",
                "DateModified": "2026-12-23 00:00:00",
            }
            | about
        )
        for name, size in zip("ICRENM", [1, 3, points, 1, samples, count], strict=True):
            file.createDimension(name, size)

        def add(name, dimensions, values, **attributes):
            variable = file.createVariable(name, "f8", tuple(dimensions))
            variable[:] = values
            variable.setncatts(attributes)

        meters = {"Type": "cartesian", "Units": "metre"}
        add("ListenerPosition", "IC", [[0, 0, 0]], **meters)
        add("ListenerUp", "IC", [[0, 0, 1]])
        add("ListenerView", "IC", [[1, 0, 0]], **meters)
        add("ReceiverPosition", "RCI", np.zeros((points, 3, 1)), **meters)
        add("EmitterPosition", "ECI", np.zeros((1, 3, 1)), **meters)
        # The renderer uses only the direction, so the distance is a placeholder.
        position = [np.degrees(azimuth), 90 - np.degrees(colatitude), np.ones(count)]
        position = np.stack(position, axis=-1)
        units = "degree, degree, metre"
        add("SourcePosition", "MC", position, Type="spherical", Units=units)
        add("Data.IR", "MRN", irs)
        add("Data.SamplingRate", "I", [fs], Units="hertz")
        add("Data.Delay", "IR", np.zeros((1, points)))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("easycom", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if sha256(args.easycom.read_bytes()) != EASYCOM_SHA256:
        parser.error(f"{args.easycom} is not the file in DATA_LICENSES.md")

    irs, azimuth, colatitude, fs = read_easycom(args.easycom)
    # The two sets of measurements start their clocks at different moments. Both
    # measured a left ear, so line those up.
    directions = unit_vectors(azimuth, colatitude)
    lag = lag_behind(Head(DEFAULT_HEAD), irs[:, LEFT_EAR], directions, fs)
    shift = round(np.median(lag) * fs)
    print(
        f"EasyCom's ear is {np.median(lag) * 1e6:+.0f} us behind KEMAR's, "
        f"with a spread of {np.std(lag) * 1e6:.0f} us; shifting by {-shift} samples"
    )

    left, rear = irs[:, LEFT_TEMPLE], irs[:, RIGHT_REAR]
    other_left, other_rear = (mirrored(x, azimuth, colatitude) for x in (left, rear))
    mics = [left, other_left, other_rear, rear, irs[:, FRONT_CENTER]]
    mics = np.stack(mics, axis=1)
    mics = np.pad(mics, [(0, 0), (0, 0), (max(0, -shift), 0)])[..., max(0, shift) :]
    about = {
        "Title": "Glasses microphones: left, right, left rear, right rear, front center",
        "Origin": "EasyCom, Device_ATFs_v2.h5, channels 1, 4 and 2, the rest mirrored",
        "License": "CC BY-NC 4.0",
    }
    write_sofa(args.out, mics, azimuth, colatitude, fs, about)
    print(f"wrote {args.out}, SHA-256 {sha256(args.out.read_bytes())}")


if __name__ == "__main__":
    main()
