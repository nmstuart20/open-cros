import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from clarity.evaluator.haspi import eb
from scipy.io import wavfile
from scipy.signal import convolve2d

import score
from score import FS, METRICS, score_runs


@pytest.fixture(scope="module")
def speech():
    """Noise with syllable-like bursts at a speaking level: 65 dB SPL."""
    rng = np.random.default_rng(0)
    bursts = np.repeat(rng.uniform(0, 1, 10) ** 2, FS // 5)
    bursts = np.convolve(bursts, np.hanning(800) / 400, "same")
    x = bursts * rng.normal(size=2 * FS)
    return x * 0.0356 / np.sqrt(np.mean(x**2))


@pytest.fixture(scope="module")
def noise():
    return np.random.default_rng(1).normal(0, 0.0356, 2 * FS)


def stock_haspi_module():
    """An untouched copy of the module that score.py changes."""
    spec = importlib.util.spec_from_file_location(eb.__name__, eb.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_alignment_matches_haspi_when_haspi_gets_it_right(speech, noise):
    stock = stock_haspi_module().input_align
    ear = speech + 0.1 * noise
    for ours, theirs in zip(
        score.known_alignment(speech, ear), stock(speech, ear), strict=True
    ):
        np.testing.assert_array_equal(ours, theirs)


def test_alignment_never_moves(speech):
    """A loud copy half a second late pulls HASPI's own alignment away, but not ours."""
    late = 3 * np.concatenate([np.zeros(FS // 2), speech[: -FS // 2]])
    stock = stock_haspi_module().input_align
    assert not np.allclose(
        stock(speech, speech + late)[1],
        stock(speech, speech)[1] + late_part(speech, late),
    )
    np.testing.assert_allclose(
        score.known_alignment(speech, speech + late)[1],
        score.known_alignment(speech, speech)[1] + late_part(speech, late),
    )


def late_part(speech, late):
    return score.known_alignment(speech, late)[1]


def test_fast_convolution_is_equivalent():
    rng = np.random.default_rng(2)
    x, column = rng.normal(size=(5000, 32)), rng.uniform(size=(200, 1))
    np.testing.assert_allclose(
        score.fast_convolve2d(x, column, "full"),
        convolve2d(x, column, "full"),
        rtol=0,
        atol=1e-10,
    )


def test_scores_repeat_exactly(speech, noise):
    ear = speech + noise
    first = score.score(speech, ear, 7, METRICS)
    np.random.normal(size=100)  # anything else using the global generator
    assert score.score(speech, ear, 7, METRICS) == first


def test_scores_move_the_right_way(speech, noise):
    def of(ear, **kwargs):
        return score.score(speech, ear, 0, METRICS, **kwargs)

    clean, some, heavy = of(speech), of(speech + 0.3 * noise), of(speech + 3 * noise)
    for metric in METRICS:
        assert clean[metric] > some[metric] > heavy[metric]
    assert clean["haspi"] > 0.95

    # Real levels matter to HASPI: whispered speech is harder with hearing loss.
    quiet = 0.03 * speech
    loss = of(quiet, audiogram=[50.0] * 6)
    assert loss["haspi"] < of(quiet)["haspi"] - 0.1


def test_louder_is_not_better(speech, noise):
    # The loudest a cheating algorithm gets: noisy speech hard against the limiter.
    ceiling = 0.355656  # CEILING_PA in crates/crosim/src/device.rs
    open_ear = speech + 0.3 * noise
    shout = np.clip(1000 * open_ear, -ceiling, ceiling)
    honest = score.haspi(speech, open_ear, 0)
    assert score.haspi(speech, open_ear + shout, 0) < honest - 0.1


@pytest.mark.filterwarnings("ignore")
def test_silence_is_an_error_not_a_score(speech):
    with pytest.raises(ValueError, match="no usable score"):
        score.score(speech, np.zeros_like(speech), 0, METRICS)


def test_runs_are_scored_once_and_only_when_needed(speech, noise, tmp_path):
    def write(path, audio):
        path.parent.mkdir(parents=True, exist_ok=True)
        wavfile.write(path, FS, audio.astype(np.float32))

    cache = tmp_path / "cache"
    write(cache / "a" / "ref.wav", speech)
    (cache / "a" / "scene.json").write_text(json.dumps({"seed": 3}))
    runs = [tmp_path / "unaided", tmp_path / "mute"]
    for run in runs:
        write(run / "a.wav", speech + noise)

    def rescore(**changes):
        settings = {"metrics": METRICS, "audiogram": score.NORMAL_HEARING} | changes
        with ThreadPoolExecutor(1) as pool:
            return score_runs(runs, cache, pool=pool, **settings)

    # The two runs hold the same ear.
    assert rescore() == 1
    texts = [(run / "scores.json").read_text() for run in runs]
    assert texts[0] == texts[1]
    assert set(json.loads(texts[0])["scenes"]["a"]) == {"ear_sha256", *METRICS}
    assert rescore() == 0

    write(runs[1] / "a.wav", speech)
    assert rescore() == 1
    assert (runs[0] / "scores.json").read_text() == texts[0]
    assert rescore(audiogram=[20.0] * 6) == 2
