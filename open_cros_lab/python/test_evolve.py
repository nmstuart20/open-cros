import asyncio
import json
import stat
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest

import claude_client
import evaluator
import evolve
from bench import LAB, Rejected
from claude_client import BUDGET_VARIABLE, RUN_VARIABLE, ClaudeClient, Stopped, spent

FACTS = {
    "delay": 3,
    "sizes": {"tables": 0, "state": 120},
    "instructions_per_block": 1024,
    "mean_gain_db": -2.0,
}


def haspi(j, harm_rate=0.0):
    return {
        "j": j,
        "mean_delta": j,
        "harm_rate": harm_rate,
        "strata": [{"stratum": "deaf_quiet", "delta": j}],
        "worst": [{"delta": -0.2, "scene": "target front, babble deaf side"}],
    }


@pytest.fixture
def scored(monkeypatch, tmp_path):
    """Replaces the bench with fixed results by split. An exception is raised."""
    results = {}

    class FakeBench:
        def __init__(self, stage):
            self.split = stage.split

        def evaluate(self, name, source):
            result = results[self.split]
            if isinstance(result, Exception):
                raise result
            return {"haspi": result}, FACTS | results.get("facts", {})

    monkeypatch.setattr(evaluator, "bench", lambda run, stage, work: FakeBench(stage))
    monkeypatch.setenv(RUN_VARIABLE, str(tmp_path))
    return results


def test_a_later_stage_always_scores_higher():
    bands = [
        [evaluator.combined_score(stage, j, 0.0, 0.0) for j in (-1, 1)]
        for stage in evaluator.STAGES
    ]
    last = evaluator.STAGES[-1]
    bands.insert(2, [evaluator.combined_score(last, j, 0.151, 0.0) for j in (-1, 1)])
    for (_, high), (low, _) in pairwise(bands):
        assert high <= low + 1e-12
    assert bands[0][0] > 0


def test_stages_stop_at_the_first_failure(scored, tmp_path):
    scored |= {"screen": haspi(-0.02), "select": RuntimeError("must not run")}
    metrics, text, stages = evaluator.assess("", tmp_path)
    assert metrics["stage"] == 1
    assert metrics["combined_score"] == pytest.approx(0.10 + 0.20 * 0.49)
    assert "Stopped here" in text
    assert "deaf_quiet: -0.02" in text
    assert "babble" not in text  # stage 1 doesn't describe scenes
    assert len(stages) == 1

    scored |= {"screen": haspi(0.02), "select": haspi(0.0), "rank": haspi(0.1, 0.2)}
    metrics, text, stages = evaluator.assess("", tmp_path)
    assert metrics["stage"] == 3
    assert metrics["combined_score"] == pytest.approx(0.60 + 0.10 * 0.55)
    assert "babble deaf side" in text
    assert metrics["log2_instructions"] == 10
    assert len(stages) == 3


def test_near_silence_ranks_below_everything_that_plays(scored, tmp_path):
    scored |= {"screen": haspi(0.0), "facts": {"mean_gain_db": -40.0}}
    scored |= {"select": RuntimeError("must not run")}
    metrics, text, _ = evaluator.assess("", tmp_path)
    assert "almost silent" in text
    worst_that_plays = evaluator.combined_score(evaluator.STAGES[0], -1, 1.0, 0.0)
    assert 0 < metrics["combined_score"] <= worst_that_plays

    # One that is quiet because it rarely plays, and helps when it does, goes on.
    scored |= {"screen": haspi(0.02), "select": haspi(-0.01)}
    scored |= {"facts": {"mean_gain_db": -25.0}}
    metrics, _, _ = evaluator.assess("", tmp_path)
    assert metrics["stage"] == 2


def test_a_rejection_scores_zero_even_late(scored, tmp_path):
    scored |= {"screen": haspi(0.1), "select": Rejected("rejected (output): NaN")}
    metrics, text, _ = evaluator.assess("", tmp_path)
    assert metrics["combined_score"] == 0
    assert text == "rejected (output): NaN"
    # OpenEvolve refuses programs without these.
    features = evolve.configure(1).database.feature_dimensions
    assert all(name in metrics for name in features)


def test_our_own_errors_give_no_score_and_stop_the_spending(scored, tmp_path):
    scored |= {"screen": RuntimeError("podman is down")}
    program = tmp_path / "program.rs"
    program.write_text("")
    with pytest.raises(RuntimeError, match="podman"):
        evaluator.evaluate(str(program))
    assert not (tmp_path / "evaluations.jsonl").exists()
    assert "podman is down" in (tmp_path / "stop").read_text()


def test_the_prompt_has_the_task_and_both_crates():
    text = evolve.configure(1).prompt.system_message
    for part in ["ADDED to the good ear", "pub struct Block", "pub struct NoiseFloor"]:
        assert part in text
    assert "mod tests" not in text
    prompt = evolve.configure(1).prompt
    assert prompt.island_system_messages == [text + evolve.RESEARCH] * 2
    assert str(LAB) not in text


def test_islands_start_from_b6_and_the_two_best_programs_of_the_pilot():
    seeds = evolve.configure(1).database.island_initial_programs
    paths = [evolve.SEED if seed is None else Path(seed) for seed in seeds]
    names = ["b6_network", "pilot_17", "b6_network", "pilot_11"]
    assert [path.stem for path in paths] == names
    # What the prompt asks for, and what OpenEvolve needs to change them.
    for path in paths:
        source = path.read_text()
        assert len(source) <= 20_000
        assert "EVOLVE-BLOCK-START" in source and "EVOLVE-BLOCK-END" in source


def test_the_prompt_mentions_weights_only_if_there_are_any():
    assert "crate::WEIGHTS` is a constant" not in evolve.system_message()
    text = evolve.configure(1, bytes(1234)).prompt.island_system_messages[0]
    assert "`&[u8]` of 1234 bytes" in text


def test_candidates_get_the_weights_of_the_run(tmp_path):
    (tmp_path / evaluator.WEIGHTS_NAME).write_bytes(b"learned")
    work = tmp_path / "work"
    work.mkdir()
    bench = evaluator.bench(tmp_path, evaluator.STAGES[0], work)
    bench.crosim = "false"  # stops right after the files are written
    with pytest.raises(evaluator.Rejected):
        bench.evaluate("run", "fn main() {}")
    assert (work / "run.weights").read_bytes() == b"learned"


@pytest.fixture
def client(monkeypatch, tmp_path):
    """A client whose `claude` is a script that answers with `answer.json`."""
    script = tmp_path / "bin/claude"
    script.parent.mkdir()
    script.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$@" > {tmp_path}/arguments\n'
        f"env > {tmp_path}/environment; ls -A > {tmp_path}/listing\n"
        f"cat > {tmp_path}/prompt; cat {tmp_path}/answer.json\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{script.parent}:/usr/bin:/bin")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv(RUN_VARIABLE, str(tmp_path))
    monkeypatch.setenv(BUDGET_VARIABLE, "1.0")
    config = SimpleNamespace(
        name="m", reasoning_effort=None, timeout=20, max_budget_usd=0.5, retries=0
    )
    return ClaudeClient(config)


def answer(tmp_path, **changes):
    usage = {
        "input_tokens": 1,
        "cache_read_input_tokens": 20,
        "cache_creation_input_tokens": 300,
        "output_tokens": 4000,
    }
    good = {
        "num_turns": 1,
        "is_error": False,
        "result": "code",
        "total_cost_usd": 0.4,
        "usage": usage,
    }
    (tmp_path / "answer.json").write_text(json.dumps(good | changes))


def ask(client):
    messages = [{"role": "user", "content": "improve this"}]
    return asyncio.run(client.generate_with_context("be good", messages))


def test_the_model_gets_the_prompt_and_only_web_tools(client, tmp_path):
    answer(tmp_path)
    assert ask(client) == "code"
    assert client.last_usage["prompt_tokens"] == 321
    assert (tmp_path / "prompt").read_text() == "improve this"
    assert (tmp_path / "listing").read_text() == ""
    assert "CLAUDE" not in (tmp_path / "environment").read_text().replace(
        str(tmp_path), ""
    )
    arguments = (tmp_path / "arguments").read_text().split("\n")
    for flag in ["--tools", "--allowedTools"]:
        assert arguments[arguments.index(flag) + 1] == "WebSearch,WebFetch"
    assert "--strict-mcp-config" in arguments


def test_calls_stop_before_the_budget_is_passed(client, tmp_path):
    answer(tmp_path)
    ask(client)
    ask(client)  # 0.4 spent, and at most 0.5 more
    with pytest.raises(Stopped, match=r"\$0.80 of \$1.00"):
        ask(client)
    assert spent(tmp_path / "calls.jsonl") == pytest.approx(0.8)


def test_failed_calls_are_counted(client, tmp_path):
    answer(tmp_path, is_error=True, subtype="error_max_budget_usd")
    with pytest.raises(RuntimeError, match="error_max_budget_usd"):
        ask(client)
    (tmp_path / "answer.json").write_text("not json")
    with pytest.raises(ValueError):
        ask(client)
    # The second one never said what it cost, so it counts at its limit.
    assert spent(tmp_path / "calls.jsonl") == pytest.approx(0.9)


def test_a_broken_evaluator_stops_the_calls(client, tmp_path):
    (tmp_path / "stop").write_text("the evaluator failed")
    with pytest.raises(Stopped, match="the evaluator failed"):
        ask(client)
    assert not (tmp_path / "calls.jsonl").exists()


def test_no_calls_means_nothing_spent(tmp_path):
    assert claude_client.spent(tmp_path / "none") == 0
