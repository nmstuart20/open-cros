import hashlib
import json

import pytest

import words


def record(source, score, stage=3.0):
    metrics = {"combined_score": score, "stage": stage, "j": score - 0.7}
    return {
        "sha256": hashlib.sha256(source.encode()).hexdigest(),
        "metrics": metrics | {"harm_rate": 0.01},
        "source": source,
    }


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A finished run, and a recognizer that hears as many words as a program says."""
    words.folder(tmp_path).mkdir()
    (words.folder(tmp_path) / "b6.rs").write_text("300")
    heard = []

    def recognize(run, programs):
        heard.append(list(programs.values()))
        return {
            name: {"words": 900, "right": int(source), "change_points": [-1.0, 1.0]}
            for name, source in programs.items()
        }

    monkeypatch.setattr(words, "recognize", recognize)

    def finish(*records):
        lines = [json.dumps(r) + "\n" for r in records]
        (tmp_path / "evaluations.jsonl").write_text("".join(lines))
        return tmp_path

    finish.heard = heard
    return finish


def test_a_higher_score_counts_only_with_as_many_words(run, capsys):
    folder = run(
        record("300", 0.88),
        record("299", 0.90),
        record("300 ", 0.89),
        record("400", 0.87),  # more words, but not a higher score
        record("299", 0.90),  # the same program again
        record("350", 0.19, stage=1.0),
    )
    first, second = words.decide(folder)
    assert (first["right"], first["better_than_b6"]) == (299, False)
    assert (second["right"], second["better_than_b6"]) == (300, True)
    assert run.heard == [["300", "299", "300 "]]
    assert json.loads((folder / "verdict.json").read_text()) == [first, second]
    assert f"{second['sha256'][:12]}.rs" in capsys.readouterr().out


def test_only_the_best_are_heard_and_none_if_b6_stays_on_top(run):
    folder = run(record("300", 0.88), *(record(str(n), n / 1000) for n in (890, 900)))
    assert [result["right"] for result in words.decide(folder, 1)] == [900]
    assert words.decide(run(record("300", 0.88), record("400", 0.8))) == []
    assert len(run.heard) == 1


def test_a_run_without_b6_has_nothing_to_compare_with(run):
    with pytest.raises(ValueError, match="did not score B6"):
        words.decide(run(record("400", 0.9)))
