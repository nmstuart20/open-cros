import numpy as np
import pytest

import render
from import_easycom import lag_behind, mirrored, write_sofa
from render import FS, Head, sha256, unit_vectors


@pytest.fixture(scope="module")
def head():
    return Head(render.DEFAULT_HEAD)


def grid():
    azimuth, colatitude = np.meshgrid(
        np.radians(range(0, 360, 6)), np.radians([60, 90, 120])
    )
    return azimuth.ravel(), colatitude.ravel()


def test_mirrored_swaps_left_and_right():
    azimuth, colatitude = grid()
    x, y, z = unit_vectors(azimuth, colatitude).T
    height, side = (np.stack([v, v], axis=-1) for v in [z + x, y])
    np.testing.assert_allclose(mirrored(side, azimuth, colatitude), -side, atol=1e-12)
    np.testing.assert_allclose(
        mirrored(height, azimuth, colatitude), height, atol=1e-12
    )


def test_a_known_lag_is_found(head):
    # The same ear, 6 samples late.
    late = np.pad(head.irs[:, 0], [(0, 0), (6, 0)])
    lag = lag_behind(head, late, head.directions, FS)
    assert np.median(lag) * FS == pytest.approx(6, abs=0.1)


def test_written_files_read_back_and_repeat(tmp_path):
    azimuth, colatitude = grid()
    irs = np.zeros((len(azimuth), 2, 64))
    irs[:, 0, 10], irs[:, 1, 20] = 1.0, 1.0
    for name in ["one.sofa", "two.sofa"]:
        write_sofa(tmp_path / name, irs, azimuth, colatitude, FS, {"Title": "test"})
    one, two = (tmp_path / name for name in ["one.sofa", "two.sofa"])
    assert sha256(one.read_bytes()) == sha256(two.read_bytes())

    read = Head(one)
    expected = unit_vectors(azimuth, colatitude)
    np.testing.assert_allclose(read.directions, expected, atol=1e-9)
    assert (np.argmax(read.irs[:, 0], axis=-1) == 10).all()
    assert (np.argmax(read.irs[:, 1], axis=-1) == 20).all()


@pytest.mark.skipif(
    not render.DEFAULT_MICS.exists(), reason="needs the glasses file, not in git"
)
def test_the_glasses_microphones_are_ahead_of_the_ears(head):
    glasses = Head(render.DEFAULT_MICS)

    def peaks(which, azimuth):
        angle = np.radians(azimuth)
        irs = which.irs[which.nearest([np.cos(angle), np.sin(angle), 0.0])]
        return np.argmax(np.abs(irs), axis=-1), np.sqrt(np.sum(irs**2, axis=-1))

    assert glasses.irs.shape[1] == 5
    # Sound from the front gets there first, and sound from behind last.
    front, back = peaks(glasses, 0)[0], peaks(glasses, 180)[0]
    assert (front[:2] < peaks(head, 0)[0]).all()
    assert (back[:2] > peaks(head, 180)[0]).all()
    # The center is ahead of the temples, and they are ahead of the rear.
    assert front[4] < front[0] < front[2] and back[4] > back[0] > back[2]
    # Both sides are the same, mirrored.
    for azimuth in [30, 90, 150]:
        for one, other in zip(
            peaks(glasses, azimuth), peaks(glasses, -azimuth), strict=True
        ):
            np.testing.assert_allclose(one[:4], other[[1, 0, 3, 2]])
        first, loudness = peaks(glasses, azimuth)
        for left, right in [(0, 1), (2, 3)]:
            assert first[left] < first[right] and loudness[left] > loudness[right]
