import json
import subprocess

import pytest
import torch

import bench
from confidence import mean_probabilities


def test_the_probability_of_each_word_is_read_where_it_was_predicted():
    # Step 0 is for a start token. Steps 1 and 2 predict the two tokens of the text.
    chances = torch.tensor(
        [[0.8, 0.1, 0.1], [0.2, 0.5, 0.3], [0.1, 0.2, 0.7], [1, 1, 1]]
    )
    logits = torch.stack([chances.log(), chances.log()])
    found = mean_probabilities(logits, [[1, 2], [0]], first=1)
    assert found == pytest.approx([(0.5 + 0.7) / 2, 0.2])


def test_whisper_is_one_more_metric_next_to_haspi(tmp_path, monkeypatch):
    def score_runs(runs, *_):
        scores = {"settings": {}, "scenes": {"a": {"haspi": 0.5}}}
        (runs[0] / "scores.json").write_text(json.dumps(scores))

    monkeypatch.setattr(bench, "score_runs", score_runs)
    monkeypatch.setattr(bench.Bench, "_listen", lambda self, run: {"a": 0.25})
    place = {"scenes": None, "work": None, "cache": None, "pool": None, "crosim": None}
    for clean, expected in [
        (None, {"haspi": 0.5}),
        ("x", {"haspi": 0.5, "whisper": 0.25}),
    ]:
        bench.Bench(**place, clean=clean)._score(tmp_path)
        scores = json.loads((tmp_path / "scores.json").read_text())
        assert scores["scenes"]["a"] == expected


def test_a_recognizer_that_fails_is_an_error_and_not_a_score(tmp_path, monkeypatch):
    failed = subprocess.CompletedProcess([], 1, "", "no model")
    monkeypatch.setattr(bench.subprocess, "run", lambda *_, **__: failed)
    lab = bench.Bench(tmp_path / "none", tmp_path, tmp_path, None, None, clean="x")
    with pytest.raises(RuntimeError, match="confidence.py failed: no model"):
        lab._listen(tmp_path)
