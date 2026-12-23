import hashlib
import json

import numpy as np
import pytest

from headroom import STRATA, by_similarity, deltas_by_stratum, draw, overall


def test_deltas_are_paired_by_scene(tmp_path):
    lines = [json.dumps({"stratum": s, "index": i}) for s in STRATA for i in range(2)]
    scenes = tmp_path / "scenes.jsonl"
    scenes.write_text("\n".join(lines) + "\n")
    hashes = [hashlib.sha256(line.encode()).hexdigest() for line in lines]
    for run, score in [("ours", lambda i: 0.5 + 0.01 * i), ("theirs", lambda _: 0.5)]:
        (tmp_path / run).mkdir()
        # Stored in another order than the scenes.
        scores = {h: {"haspi": score(i)} for i, h in reversed([*enumerate(hashes)])}
        text = json.dumps({"scenes": scores})
        (tmp_path / run / "scores.json").write_text(text)

    deltas = deltas_by_stratum(scenes, tmp_path / "ours", tmp_path / "theirs")
    assert list(deltas) == list(STRATA)
    np.testing.assert_allclose(
        np.concatenate(list(deltas.values())), 0.01 * np.arange(2 * len(STRATA))
    )


def test_similar_voices_are_reported_separately(tmp_path):
    lines = [
        json.dumps({"stratum": "cocktail_deaf", "pitch_gap": gap})
        for gap in [0.5, 3.9, 4.0, 12.0]
    ]
    # Babble has no pitch, so it counts as neither.
    lines.append(json.dumps({"stratum": "front_diffuse"}))
    scenes = tmp_path / "scenes.jsonl"
    scenes.write_text("\n".join(lines) + "\n")
    hashes = [hashlib.sha256(line.encode()).hexdigest() for line in lines]
    for run, step in [("ours", 0.1), ("theirs", 0.0)]:
        (tmp_path / run).mkdir()
        scores = {h: {"haspi": step * i} for i, h in enumerate(hashes)}
        text = json.dumps({"scenes": scores})
        (tmp_path / run / "scores.json").write_text(text)

    similar, different = by_similarity(scenes, tmp_path / "ours", tmp_path / "theirs")
    np.testing.assert_allclose(similar, [0.0, 0.1])
    np.testing.assert_allclose(different, [0.2, 0.3])


def test_strata_count_equally_and_the_interval_covers_the_truth():
    rng = np.random.default_rng(3)
    deltas = {"few": rng.normal(0.1, 0.1, 20), "many": rng.normal(0.3, 0.1, 400)}
    mean, (low, high) = overall(deltas, rng)
    assert mean == pytest.approx((deltas["few"].mean() + deltas["many"].mean()) / 2)
    assert low < 0.2 < high
    assert high - low < 0.08


def test_the_chart_is_repeatable(tmp_path):
    rng = np.random.default_rng(4)
    series = {name: {s: rng.normal(size=8) for s in STRATA} for name in "abc"}
    draw(series, tmp_path / "one.svg")
    draw(series, tmp_path / "two.svg")
    assert (tmp_path / "one.svg").read_bytes() == (tmp_path / "two.svg").read_bytes()
