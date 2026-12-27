import json
import subprocess

import numpy as np
import pyroomacoustics as pra
import pytest
from pyroomacoustics.directivities import MeasuredDirectivityFile, Rotation3D
from scipy.io import wavfile
from scipy.signal import butter, correlate, sosfilt

import render
from import_easycom import write_sofa
from render import FS, Head, load_head, render_to_cache, rms, room_responses

PLACES = ["ear_good", "mic_good", "mic_deaf"]
STEMS = [f"{sound}_{place}" for sound in ["target", "noise"] for place in PLACES]
STEMS += ["ref"]
HEAD = render.DEFAULT_HEAD
HEAD_SHA = render.sha256(HEAD.read_bytes())


@pytest.fixture(scope="module")
def head():
    return Head(HEAD)


@pytest.fixture(scope="module")
def sources(tmp_path_factory):
    """Two unrelated noise recordings, standing in for speech and babble."""
    root = tmp_path_factory.mktemp("sources")
    for seed, name in enumerate(["speech", "babble"]):
        audio = np.random.default_rng(seed).normal(0, 3000, 3 * FS)
        wavfile.write(root / f"{name}.wav", FS, audio.astype(np.int16))
    return root


def placed(root, kind, azimuth, distance=1.0, start=FS):
    angle = np.radians(azimuth)
    return {
        "kind": kind,
        "path": f"{kind}.wav",
        "sha256": render.sha256((root / f"{kind}.wav").read_bytes()),
        "start_sample": start,
        "position_m": [
            2.5 + distance * np.cos(angle),
            2.5 + distance * np.sin(angle),
            1.2,
        ],
    }


def scene(root, target=0.0, noise=(90.0,), **changes):
    return {
        "renderer_version": render.RENDERER_VERSION,
        "samples": FS,
        "head_sha256": HEAD_SHA,
        "mics_sha256": HEAD_SHA,
        "deaf_side": "left",
        "listener_m": [2.5, 2.5, 1.2],
        "room_m": [6.0, 5.0, 2.7],
        "rt60_s": 0.3,
        "target": placed(root, "speech", target),
        "target_level_db_spl": 65.0,
        "noise": [
            placed(root, "babble", a, start=100 * i) for i, a in enumerate(noise)
        ],
        "snr_db": 0.0,
    } | changes


def db(x):
    return 20 * np.log10(x)


def spl(x):
    return db(rms(x) / render.P_REF)


def test_left_is_left(head):
    """Checks the SOFA channel order, the azimuth direction and the head's facing."""
    for azimuth, louder, quieter in [(90, 0, 1), (-90, 1, 0)]:
        angle = np.radians(azimuth)
        ears = head.irs[head.nearest([np.cos(angle), np.sin(angle), 0.0])]
        assert db(rms(ears[louder]) / rms(ears[quieter])) > 5
        # Sound also reaches the near ear first.
        first = np.argmax(np.abs(ears), axis=-1)
        assert first[louder] < first[quieter]


@pytest.mark.parametrize("deaf_side", ["left", "right"])
def test_stems_are_on_the_right_side(head, sources, deaf_side):
    sign = 1 if deaf_side == "left" else -1
    s = scene(sources, target=-90 * sign, noise=[90 * sign], deaf_side=deaf_side)
    stems = render.render(s, sources, head, head)
    assert spl(stems["target_mic_good"]) > spl(stems["target_mic_deaf"]) + 2
    assert spl(stems["noise_mic_deaf"]) > spl(stems["noise_mic_good"]) + 2
    # These microphones are at the ears.
    for sound in ["target", "noise"]:
        np.testing.assert_array_equal(
            stems[f"{sound}_ear_good"], stems[f"{sound}_mic_good"]
        )


def sofa_responses(path):
    """As they are in the file, before `Head` equalizes them."""
    file = MeasuredDirectivityFile(path, fs=None)
    return file.impulse_responses.astype(np.float64)


@pytest.fixture(scope="module")
def late_mics(tmp_path_factory):
    """Microphones that hear what the ears do, 5 samples later."""
    path = tmp_path_factory.mktemp("mics") / "late.sofa"
    head = Head(HEAD)
    irs = np.pad(head.irs, [(0, 0), (0, 0), (5, 0)])
    x, y, z = head.directions.T
    write_sofa(path, irs, np.arctan2(y, x) % (2 * np.pi), np.arccos(z), FS, {})
    return path


@pytest.mark.parametrize("deaf_side", ["left", "right"])
def test_microphones_have_their_own_responses(head, sources, late_mics, deaf_side):
    s = scene(sources, target=-60, deaf_side=deaf_side)
    at_ears = render.render(s, sources, head, head)
    stems = render.render(s, sources, head, Head(late_mics))
    # Nothing outside the device depends on the microphones.
    for name in ["target_ear_good", "noise_ear_good", "ref"]:
        np.testing.assert_array_equal(stems[name], at_ears[name])
    for name in ["target_mic_good", "target_mic_deaf", "noise_mic_deaf"]:
        late, early = stems[name][5:], at_ears[name][:-5]
        assert db(rms(late - early) / rms(early)) < -30


# How late each microphone of the file below is: left, right, left rear, right rear, center.
LATE = [5, 7, 11, 13, 17]


@pytest.fixture(scope="module")
def five_mics(tmp_path_factory):
    """Microphones that all hear what the left ear does, each with its own delay."""
    path = tmp_path_factory.mktemp("mics") / "five.sofa"
    head = Head(HEAD)
    left = head.irs[:, 0]
    irs = [np.pad(left, [(0, 0), (late, max(LATE) - late)]) for late in LATE]
    x, y, z = head.directions.T
    azimuth, colatitude = np.arctan2(y, x) % (2 * np.pi), np.arccos(z)
    write_sofa(path, np.stack(irs, axis=1), azimuth, colatitude, FS, {})
    return path


@pytest.mark.parametrize("deaf_side", ["left", "right"])
def test_five_microphones_are_named_by_side(head, sources, five_mics, deaf_side):
    s = scene(sources, target=0, deaf_side=deaf_side)
    stems = render.render(s, sources, head, Head(five_mics))
    names = ["deaf", "good", "deaf_rear", "good_rear", "center"]
    if deaf_side == "right":
        names = ["good", "deaf", "good_rear", "deaf_rear", "center"]
    for sound in ["target", "noise"]:
        first = stems[f"{sound}_mic_{names[0]}"]
        for name, late in zip(names, LATE, strict=True):
            extra = late - LATE[0]
            mic = stems[f"{sound}_mic_{name}"]
            error = rms(mic[extra:] - first[: len(first) - extra]) / rms(first)
            # Room reflections arrive between samples, so not exactly the same.
            assert db(error) < -30, name


def test_more_microphones_leave_the_first_two_alone(head, sources, late_mics, tmp_path):
    two = Head(late_mics)
    # From `head`, as in `late_mics`, so that both files hold the same directions to the
    # last bit. Some reflections are exactly between two, and rounding would pick one.
    x, y, z = head.directions.T
    irs = sofa_responses(late_mics)
    others = np.random.default_rng(0).normal(size=(len(x), 3, irs.shape[2]))
    irs = np.concatenate([irs, others], axis=1)
    path = tmp_path / "five.sofa"
    write_sofa(path, irs, np.arctan2(y, x) % (2 * np.pi), np.arccos(z), FS, {})
    s = scene(sources, target=-60)
    before = render.render(s, sources, head, two)
    after = render.render(s, sources, head, Head(path))
    assert len(after) == len(before) + 6
    for name, stem in before.items():
        np.testing.assert_array_equal(stem, after[name])


def test_other_numbers_of_microphones_are_refused():
    with pytest.raises(ValueError, match="2 or 5 microphones, not 3"):
        render.places("left", 3)


def test_the_manifest_decides_which_microphones_are_used(sources, late_mics, tmp_path):
    changed = scene(sources, mics_sha256=render.sha256(late_mics.read_bytes()))
    for s, cache in [(scene(sources), "ears"), (changed, "late")]:
        line = json.dumps(s)
        assert render_to_cache(line, sources, HEAD, late_mics, tmp_path / cache)
        [folder] = (tmp_path / cache).iterdir()
        ear, mic = (
            (folder / f"target_{place}.wav").read_bytes()
            for place in ["ear_good", "mic_good"]
        )
        assert (ear == mic) == (cache == "ears")


def test_matches_pyroomacoustics(head):
    """The grouped sum must equal the package's own reflection-by-reflection one."""
    size, listener, source = [5.0, 5.0, 2.5], [2.5, 2.5, 1.2], [3.0, 3.9, 1.2]
    order = 6
    room = pra.ShoeBox(size, fs=FS, materials=pra.Material(0.4), max_order=order)
    room.add_source(source)

    sofa = MeasuredDirectivityFile(HEAD, fs=None)
    sofa.impulse_responses, sofa.fs = head.irs, FS
    facing_x = Rotation3D([0, 0], "yz", degrees=True)
    ears = [sofa.get_mic_directivity(i, facing_x) for i in (0, 1)]
    positions = np.array([listener, listener]).T
    room.add_microphone_array(pra.MicrophoneArray(positions, FS, directivity=ears))
    pra.constants.set("rir_hpf_enable", False)
    try:
        room.compute_rir()
    finally:
        pra.constants.set("rir_hpf_enable", True)

    ours, _ = room_responses(head, size, 0.4, order, listener, source, longest_s=10)
    for ear in (0, 1):
        theirs = sosfilt(render.HIGH_PASS, room.rir[ear][0][render.FRAC_DELAY // 2 :])
        n = min(len(theirs), ours.shape[-1])
        assert db(rms(ours[ear, :n] - theirs[:n]) / rms(theirs[:n])) < -80


@pytest.mark.parametrize("rt60", [0.25, 0.5, 0.8])
def test_reverberation_time(head, rt60):
    """In the speech band. Sabine's formula runs long in flat, reverberant rooms."""
    size = [6.0, 5.0, 2.7]
    absorption, order = pra.inverse_sabine(rt60, size)
    args = (size, absorption, order, [2.5, 2.5, 1.2], [3.0, 3.9, 1.2])
    center = room_responses(head, *args, longest_s=rt60)[0][2]
    center = sosfilt(butter(4, [250, 7000], "bandpass", fs=FS, output="sos"), center)
    decay = np.cumsum(center[::-1] ** 2)[::-1]
    decay = 10 * np.log10(decay / decay[0])
    measured = 3 * (np.argmax(decay < -25) - np.argmax(decay < -5)) / FS
    assert measured == pytest.approx(rt60, rel=0.25)


def test_head_is_flat_on_average(head):
    power = np.mean(np.abs(np.fft.rfft(head.irs, 2048)) ** 2, axis=(0, 1))
    freq = np.fft.rfftfreq(2048, 1 / FS)
    band = power[(freq > 150) & (freq < 7000)]
    assert np.abs(10 * np.log10(band)).max() < 1


def test_level_and_snr(head, sources):
    """With sound from all around, each ear is close to the level set at the head
    center, and the noise is stored at 0 dB SNR."""
    around = range(-180, 180, 60)
    stems = render.render(scene(sources, noise=around), sources, head, head)
    assert spl(stems["ref"]) == pytest.approx(65, abs=0.01)
    for name in STEMS[:-1]:
        assert spl(stems[name]) == pytest.approx(65, abs=3)

    louder = scene(sources, noise=around, target_level_db_spl=75.0)
    louder = render.render(louder, sources, head, head)
    for name in STEMS:
        np.testing.assert_allclose(louder[name], stems[name] * 10**0.5, rtol=1e-9)


def test_partners_take_turns(head, sources):
    """Each turn is heard only in its own span, at the target level, and the reference
    follows from one talker to the next."""
    s = scene(sources, target=20, rt60_s=0.2)
    s["target"]["span"] = [0, 7000]
    s["more_targets"] = [placed(sources, "babble", -20) | {"span": [8000, FS]}]
    stems = render.render(s, sources, head, head)
    for span in [slice(0, 7000), slice(8000, FS)]:
        ear, ref = stems["target_ear_good"][span], stems["ref"][span]
        assert spl(ref) == pytest.approx(65, abs=0.1)
        assert spl(ear) == pytest.approx(65, abs=4)
        lag = np.argmax(np.abs(correlate(ear, ref))) - (len(ref) - 1)
        assert abs(lag) <= 2
    # The pause holds only the room's echo of the first turn.
    assert (stems["ref"][7100:8000] == 0).all()

    first = render.render(
        {k: v for k, v in s.items() if k != "more_targets"}, sources, head, head
    )
    np.testing.assert_allclose(
        first["target_ear_good"][:8000], stems["target_ear_good"][:8000], atol=1e-12
    )


def test_noise_sources_can_differ_in_level(head, sources):
    s = scene(sources, noise=[90.0, -90.0])
    loud, quiet = (
        render.render(scene(sources, noise=[a]), sources, head, head)
        for a in [90.0, -90.0]
    )
    # The two sources start at different places in the recording.
    s["noise"][1]["start_sample"] = 0
    s["noise"][1]["level_db"] = -10.0
    both = render.render(s, sources, head, head)["noise_mic_deaf"]
    loud, quiet = loud["noise_mic_deaf"], quiet["noise_mic_deaf"]
    gains = np.linalg.lstsq(np.stack([loud, quiet], axis=-1), both)[0]
    assert db(gains[1] / gains[0]) == pytest.approx(-10, abs=1e-6)


@pytest.mark.parametrize("azimuth", [-90.0, 0.0, 90.0])
@pytest.mark.parametrize("start", [0, FS])
def test_ref_lines_up_with_the_good_ear(head, sources, azimuth, start):
    s = scene(sources, rt60_s=0.2)
    s["target"] = placed(sources, "speech", azimuth, start=start)
    stems = render.render(s, sources, head, head)
    correlation = correlate(stems["target_ear_good"], stems["ref"])
    lag = np.argmax(np.abs(correlation)) - (FS - 1)
    assert abs(lag) <= 2


def test_rendering_twice_gives_identical_files(sources, tmp_path):
    line = json.dumps(scene(sources))
    folder = render.sha256(line.encode())
    for run in ["one", "two"]:
        assert render_to_cache(line, sources, HEAD, HEAD, tmp_path / run)
        load_head.cache_clear()
    assert not render_to_cache(line, sources, HEAD, HEAD, tmp_path / "one")

    files = sorted(p.name for p in (tmp_path / "one" / folder).iterdir())
    assert files == sorted([f"{s}.wav" for s in STEMS] + ["scene.json"])
    for name in files:
        one, two = (tmp_path / run / folder / name for run in ["one", "two"])
        assert one.read_bytes() == two.read_bytes()

    fs, audio = wavfile.read(tmp_path / "one" / folder / "ref.wav")
    assert (fs, audio.dtype, audio.shape) == (FS, np.float32, (FS,))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"renderer_version": 0}, "needs renderer 0"),
        ({"head_sha256": "0" * 64}, "not the response file"),
        ({"mics_sha256": "0" * 64}, "not the response file"),
    ],
)
def test_mismatched_inputs_are_refused(sources, tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        render_to_cache(
            json.dumps(scene(sources, **change)), sources, HEAD, HEAD, tmp_path
        )
    assert list(tmp_path.iterdir()) == []


def test_edited_or_silent_recordings_are_refused(head, sources, tmp_path):
    edited = scene(sources)
    edited["target"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="has changed"):
        render.render(edited, sources, head, head)

    wavfile.write(tmp_path / "speech.wav", FS, np.zeros(3 * FS, np.int16))
    wavfile.write(tmp_path / "babble.wav", FS, np.ones(3 * FS, np.int16))
    with pytest.raises(ValueError, match="silent"), np.errstate(all="ignore"):
        render.render(scene(tmp_path), tmp_path, head, head)


def test_renders_what_crosim_generates(sources, tmp_path):
    """Fails if the Rust and Python sides disagree on the format or version."""
    catalog = sources / "sources.toml"
    catalog.write_text(
        "".join(
            f'[[source]]\npath = "{kind}.wav"\nkind = "{kind}"\n'
            f'groups = ["{kind}"]\nsplit = "screen"\n'
            for kind in ["speech", "babble"]
        )
    )
    lab = HEAD.parent.parent
    out = tmp_path / "scenes.jsonl"
    command = ["cargo", "run", "--quiet", "--locked", "-p", "crosim", "--", "gen"]
    command += [lab / "scenes/deaf_noise_good.toml", "--split", "screen"]
    command += ["--count", "1", "--sources", catalog, "--head", HEAD]
    command += ["--mics", HEAD, "--out", out]
    subprocess.run(command, cwd=lab, check=True)

    [line] = out.read_text().splitlines()
    assert render_to_cache(line, sources, HEAD, HEAD, tmp_path / "cache")
