import asyncio
import json
import re
import stat
import sys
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
            heard = {"whisper": results["words"]} if self.split == "rank" else {}
            return {"haspi": result} | heard, FACTS | results.get("facts", {})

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
    scored |= {"words": haspi(0.02)}
    metrics, text, stages = evaluator.assess("", tmp_path)
    assert metrics["stage"] == 3
    assert metrics["combined_score"] == pytest.approx(0.60 + 0.10 * 0.54)
    assert metrics["words"] == 0.02
    assert metrics["fitness"] == pytest.approx((0.1 + 3 * 0.02) / 2)
    assert "F +0.0800 = (J + 3 W) / 2" in text
    assert "deaf_quiet: +0.1000, +0.0200" in text
    assert "babble deaf side" in text
    assert metrics["log2_instructions"] == 10
    assert "Source: 0 characters" in text
    assert len(stages) == 3


def test_words_can_outweigh_a_higher_j():
    # B6, and the program that beat it on J in the first long run (SPEC §9.5).
    rank = evaluator.STAGES[-1]
    b6 = evaluator.combined_score(rank, 0.211, 0.02, 0.0, 0.0630)
    assert evaluator.combined_score(rank, 0.217, 0.02, 0.0, 0.0573) < b6
    assert evaluator.combined_score(rank, 0.151, 0.07, 0.0, 0.1879) > b6
    assert evaluator.fitness(0.0, 0.0) == 0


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
        assert len(source) <= 30_000
        assert "EVOLVE-BLOCK-START" in source and "EVOLVE-BLOCK-END" in source


def test_the_prompt_mentions_weights_only_if_there_are_any():
    assert "crate::WEIGHTS` is a constant" not in evolve.system_message()
    message = evolve.system_message(bytes(1234))
    text = evolve.configure(1, message=message).prompt.island_system_messages[0]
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
    monkeypatch.setattr(ClaudeClient, "failures", 0)
    monkeypatch.setattr(claude_client, "REFUSAL_S", 0)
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
    assert "is spent" in (tmp_path / "stop").read_text()


def test_failed_calls_are_counted(client, tmp_path):
    answer(tmp_path, is_error=True, result=None, subtype="error_max_budget_usd")
    with pytest.raises(RuntimeError, match="error_max_budget_usd"):
        ask(client)
    (tmp_path / "answer.json").write_text("not json")
    with pytest.raises(RuntimeError, match="ended with 0: not json"):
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


LIMIT = "You've hit your session limit"


def test_calls_that_keep_failing_stop_the_run_and_say_why(client, tmp_path):
    # As at a usage limit, where `subtype` says that all went well.
    limit = {"is_error": True, "subtype": "success", "result": LIMIT}
    answer(tmp_path, total_cost_usd=0, **limit)
    for _ in range(2):
        with pytest.raises(RuntimeError, match=LIMIT) as failure:
            ask(client)
        assert not isinstance(failure.value, Stopped)
    # An answer in between starts the count again.
    answer(tmp_path, total_cost_usd=0)
    ask(client)
    answer(tmp_path, total_cost_usd=0, **limit)
    for _ in range(2):
        with pytest.raises(RuntimeError, match=LIMIT):
            ask(client)
    assert not (tmp_path / "stop").exists()
    with pytest.raises(Stopped, match=f"3 calls in a row failed.*{LIMIT}"):
        ask(client)
    assert LIMIT in (tmp_path / "stop").read_text()
    calls = evolve.read_lines(tmp_path / "calls.jsonl")
    assert [call["ok"] for call in calls] == [False, False, True, False, False, False]
    assert calls[-1]["error"] == LIMIT


def test_a_timeout_is_logged_without_the_prompt(client, tmp_path):
    answer(tmp_path)
    client.timeout = 0.001
    with pytest.raises(RuntimeError, match="no answer in 0.001 s"):
        ask(client)
    assert "be good" not in (tmp_path / "calls.jsonl").read_text()


def test_the_length_limit_is_the_same_everywhere():
    lint = (LAB / "crates/crosim/src/lint.rs").read_text()
    limit = int(re.search(r"MAX_SOURCE_CHARS: usize = ([\d_]+);", lint)[1])
    assert evolve.configure(1).max_code_length == limit
    assert f"{limit:,} characters" in evolve.system_message()


def write_lines(path, records):
    path.write_text("".join(json.dumps(record) + "\n" for record in records))


def test_resuming_after_a_crash_drops_what_the_checkpoint_lacks(tmp_path):
    for iteration in [5, 10]:
        folder = evolve.checkpoint(tmp_path, iteration)
        folder.mkdir(parents=True)
        (folder / "metadata.json").touch()
    evolve.checkpoint(tmp_path, 15).mkdir()  # the crash came while saving
    steps = [{"iteration": n} for n in (8, 9, 10, 11, 12)]
    write_lines(tmp_path / evolve.TRACE, steps)
    no_call = {"iteration": 7, "llm_response": None}
    write_lines(tmp_path / evolve.FAILURES, [no_call])
    assert evolve.finished(tmp_path) == 12
    assert evolve.rewind(tmp_path) == 10
    assert evolve.read_lines(tmp_path / evolve.TRACE) == steps[:3]
    assert evolve.read_lines(tmp_path / f"dropped_{evolve.TRACE}") == steps[3:]
    assert evolve.read_lines(tmp_path / evolve.FAILURES) == [no_call]


def test_a_checkpoint_from_after_the_last_answer_gets_its_number(tmp_path):
    # OpenEvolve saves one at the end even if the last calls failed.
    for iteration in [5, 12]:
        folder = evolve.checkpoint(tmp_path, iteration)
        folder.mkdir(parents=True)
        (folder / "metadata.json").write_text(str(iteration))
    write_lines(tmp_path / evolve.TRACE, [{"iteration": 9}])
    failed = [{"iteration": n, "llm_response": None} for n in (10, 11, 12)]
    write_lines(tmp_path / evolve.FAILURES, failed)
    for _ in range(2):  # the second time there is nothing left to do
        assert evolve.rewind(tmp_path) == 9
        assert not evolve.checkpoint(tmp_path, 12).exists()
        saved = evolve.checkpoint(tmp_path, 9) / "metadata.json"
        assert saved.read_text() == "12"
        assert not evolve.read_lines(tmp_path / evolve.FAILURES)


SCORER = """
from openevolve.evaluation_result import EvaluationResult

def evaluate(path):
    size = float(len(open(path).read()))
    metrics = {"combined_score": size / 1e5, "stage": 1.0}
    metrics |= {"log2_instructions": size, "mean_gain_db": 0.0}
    return EvaluationResult(metrics=metrics, artifacts={"feedback": f"size {size}"})
"""

# Answers until the file `limit` says how many calls are left, and then reports a limit.
CLAUDE = r"""#!/usr/bin/env python3
import json, pathlib, sys
sys.stdin.read()
left = pathlib.Path("{folder}/left")
count = int(left.read_text())
left.write_text(str(count - 1))
line = "// EVOLVE-BLOCK-START"
change = f"<<<<<<< SEARCH\n{{line}}\n=======\n{{line}}\n// {{count}}\n>>>>>>> REPLACE"
usage = dict.fromkeys(["input_tokens", "output_tokens"], 1)
usage |= dict.fromkeys(["cache_read_input_tokens", "cache_creation_input_tokens"], 0)
answer = {{"usage": usage, "num_turns": 1, "subtype": "success"}}
if count > 0:
    answer |= {{"is_error": False, "result": change, "total_cost_usd": 0.1}}
else:
    answer |= {{"is_error": True, "result": "{limit}", "total_cost_usd": 0}}
print(json.dumps(answer))
"""


def test_a_run_stops_at_a_usage_limit_and_resumes(monkeypatch, tmp_path):
    """With the real OpenEvolve, but a script for `claude` and a scorer that only counts."""
    script = tmp_path / "bin/claude"
    script.parent.mkdir()
    script.write_text(CLAUDE.format(folder=tmp_path, limit=LIMIT))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    scorer = tmp_path / "scorer.py"
    scorer.write_text(SCORER)
    settings = evolve.SETTINGS.read_text()
    settings = settings.replace("../candidates", str(LAB / "candidates"))
    settings = settings.replace("retries: 1", "retries: 0")
    settings = settings.replace("full_rewrite_probability: 0.15", "")
    settings += "full_rewrite_probability: 0.0\n"
    run = tmp_path / "run"
    run.mkdir()
    for path in [tmp_path / evolve.SETTINGS_NAME, run / evolve.SETTINGS_NAME]:
        path.write_text(settings)
    (run / evolve.MESSAGE_NAME).write_text("the task")
    monkeypatch.setattr(evolve, "SETTINGS", tmp_path / evolve.SETTINGS_NAME)
    monkeypatch.setattr(evolve, "SCORER", scorer)
    monkeypatch.setenv(
        "PATH", f"{script.parent}:{Path(sys.executable).parent}:/usr/bin"
    )
    monkeypatch.setenv(RUN_VARIABLE, str(run))
    monkeypatch.setenv(BUDGET_VARIABLE, "100")

    (tmp_path / "left").write_text("6")
    assert not evolve.evolve(run, 40)
    assert LIMIT in (run / "stop").read_text()
    assert len(evolve.read_lines(run / "calls.jsonl")) == 6 + 3
    assert evolve.finished(run) == 6
    before = evolve.read_lines(run / evolve.TRACE)
    assert [step["iteration"] for step in before] == [1, 2, 3, 4, 5, 6]

    (tmp_path / "left").write_text("100")
    (run / "stop").unlink()
    assert evolve.evolve(run, 12, resume=True)
    trace = evolve.read_lines(run / evolve.TRACE)
    assert [step["iteration"] for step in trace] == list(range(1, 13))
    assert trace[:6] == before
    # Only the calls that failed were left out, and nothing was bought twice.
    assert not evolve.read_lines(run / evolve.FAILURES)
    assert len(evolve.read_lines(run / "calls.jsonl")) == 9 + 6
    # It built on the programs from before, and didn't start over.
    programs = evolve.checkpoint(run, 6).glob("programs/*.json")
    assert trace[6]["parent_id"] in [path.stem for path in programs]
