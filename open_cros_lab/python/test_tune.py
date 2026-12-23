import json

import optuna
import pytest

from tune import LAB, START, first_of_each_template, suggest, with_constants

B3 = (LAB / "candidates/b3_gate.rs").read_text()


def test_every_tuned_constant_exists_in_the_gate():
    values = suggest(optuna.trial.FixedTrial(START[1]))
    tuned = with_constants(B3, values)
    assert "const OPEN_DB: f32 = -2.0;" in tuned
    assert "const CLOSED_DB: f32 = -1.0;" in tuned
    assert "const CLOSED_GAIN: f32 = 0.0;" in tuned
    assert len(tuned.splitlines()) == len(B3.splitlines())


def test_first_start_is_the_gate_as_written():
    assert with_constants(B3, suggest(optuna.trial.FixedTrial(START[0]))) == B3


def test_unknown_constants_are_an_error():
    with pytest.raises(ValueError, match="found 0"):
        with_constants(B3, {"NOPE": 1.0})


def test_the_few_scenes_cover_every_template(tmp_path):
    path = tmp_path / "scenes.jsonl"
    scenes = [{"template": t, "index": i} for t in "ab" for i in range(5)]
    path.write_text("\n".join(map(json.dumps, scenes)))
    few = [json.loads(line) for line in first_of_each_template(path, 2)]
    assert few == [{"template": t, "index": i} for t in "ab" for i in range(2)]
