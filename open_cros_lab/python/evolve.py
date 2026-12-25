"""Run OpenEvolve on the hearing problem and report what it cost (SPEC §9).

    uv run evolve.py ../cache/evolve/pilot --iterations 20 --budget-usd 10
    uv run evolve.py ../cache/evolve/pilot --summary
    uv run evolve.py ../cache/evolve/pilot --resume --iterations 40 --budget-usd 20

The folder ends up with every prompt, response, program, score and call. It must not exist
yet, except to resume. Needs the sandbox image (`Containerfile`), `claude` signed in and
B6's weights (`train.py`). Ends by comparing the best programs with B6 by words right
(`words.py`).

A run stops early at the budget, when calls keep failing, when scoring fails, or if you
write a file called `stop` into its folder. Programs already paid for are still scored.
`--resume` goes on from there with the settings the run started with. The iterations and the
budget are those of the whole run.
"""

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from statistics import mean

from openevolve import OpenEvolve
from openevolve.config import load_config
from openevolve.controller import EvolutionFailedError

import evaluator
import words
from bench import LAB, first_of_each_template
from claude_client import BUDGET_VARIABLE, RUN_VARIABLE, ClaudeClient, Stopped, spent

# Island 0 starts here, and the others as `evolve/config.yaml` says.
SEED = words.B6
# From `train.py`, for all programs in the run. Not in git, so it may be missing.
WEIGHTS = SEED.with_suffix(".weights")
SETTINGS = LAB / "evolve/config.yaml"
SCORER = LAB / "python/evaluator.py"
# Copies in the run folder, so that a resumed run asks for the same as before.
SETTINGS_NAME = "config.yaml"
MESSAGE_NAME = "system_message.md"
# What OpenEvolve writes there: iterations with a program, and those without.
TRACE = "evolution_trace.jsonl"
FAILURES = "evolution_trace_failures.jsonl"

# Left to itself the model never searched. These islands must, and the others may, so that
# a run also shows whether research pays.
RESEARCH_ISLANDS = 2
RESEARCH = """
# Research first

Before you write any code, search the web for an idea that the programs in the prompt don't
use yet, and read at least one paper or project page about it. Then adapt it to the rules
above and name the page's address in your answer.
"""


# Added if the run has weights.
ABOUT_WEIGHTS = """
# crate::WEIGHTS

`crate::WEIGHTS` is a constant `&[u8]` of {bytes} bytes: the trained weights of a small
recurrent network that sets the gain of 48 frequency bands for both mics. A program that
uses it shows the layout. If none in the prompt does, leave it alone. The weights are fixed, and so is the meaning of the network's
inputs and outputs: change what they are and the weights are useless. What can change is
everything around it, such as how gains are smoothed, limited, combined with other
estimates or turned into filters. A program that doesn't use the weights needn't mention
them. If it does, they count toward the 1,088 KiB of constants.
"""


def system_message(weights=b""):
    """The task, and the only two crates a candidate can build on."""
    text = (LAB / "evolve/system_message.md").read_text()
    for crate in ["cros-abi", "cros-dsp"]:
        source = (LAB / f"crates/{crate}/src/lib.rs").read_text()
        source = source.split("#[cfg(test)]")[0].strip()
        text += f"\n# {crate}\n\n```rust\n{source}\n```\n"
    if weights:
        text += ABOUT_WEIGHTS.format(bytes=len(weights))
    return text


def prepare(run):
    """Copies what must not change during the run, and scores hearing without a device."""
    weights = WEIGHTS.read_bytes()  # fails here if B6 was never trained
    run.mkdir(parents=True)
    # A copy, so that rebuilding crosim can't change the rules halfway.
    shutil.copy2(LAB / "target/release/crosim", run / "crosim")
    (run / evaluator.WEIGHTS_NAME).write_bytes(weights)
    shutil.copy2(SETTINGS, run / SETTINGS_NAME)
    (run / MESSAGE_NAME).write_text(system_message(weights))
    check_sandbox(run)
    for stage in evaluator.STAGES:
        folder = run / "stages" / stage.split
        folder.mkdir(parents=True)
        lines = first_of_each_template(
            LAB / f"cache/{stage.split}.jsonl", stage.per_template
        )
        (folder / "scenes.jsonl").write_text("\n".join(lines) + "\n")
        evaluator.bench(run, stage).prepare()
    words.prepare(run)


def check_sandbox(run):
    """Before anything is bought: the sandbox works and matches the run's crosim."""
    gate = [run / "crosim", "gate", "--sandbox", SEED]
    subprocess.run(gate, check=True)


def configure(iterations, settings=SETTINGS, message=None):
    config = load_config(settings)
    config.max_iterations = iterations
    message = message or system_message()
    # By default only the 100 oldest programs come with their feedback.
    config.database.max_snapshot_artifacts = None
    config.prompt.system_message = message
    config.prompt.island_system_messages = [message + RESEARCH] * RESEARCH_ISLANDS
    for model in config.llm.models + config.llm.evaluator_models:
        model.init_client = ClaudeClient
    return config


def read_lines(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def finished(run):
    """The last iteration that got an answer from a model, or 0."""
    steps = read_lines(run / TRACE)
    # The others have no program because the call failed, so they can be repeated.
    steps += [step for step in read_lines(run / FAILURES) if step.get("llm_response")]
    return max((step["iteration"] for step in steps), default=0)


def checkpoint(run, iteration):
    return run / "checkpoints" / f"checkpoint_{iteration}"


def rewind(run):
    """Makes the logs and the newest checkpoint end at the same iteration, and returns it.
    What it takes out of a log goes to `dropped_` and the log's name."""
    saved = [path.parent.name for path in run.glob("checkpoints/*/metadata.json")]
    if not saved:
        raise FileNotFoundError(f"{run} has no checkpoint to resume from")
    newest = max(int(name.removeprefix("checkpoint_")) for name in saved)
    # A crash loses the iterations since the checkpoint, and failed calls come after `done`.
    done = min(newest, finished(run))
    for name in [TRACE, FAILURES]:
        path = run / name
        lines = path.read_text().splitlines(keepends=True) if path.exists() else []
        kept = [line for line in lines if json.loads(line)["iteration"] <= done]
        dropped = [line for line in lines if json.loads(line)["iteration"] > done]
        if dropped:
            with (run / f"dropped_{name}").open("a") as log:
                log.writelines(dropped)
            path.write_text("".join(kept))
    if newest > done:
        # It holds the programs up to `done`. Under its own name, the next resume would
        # take it for newer than the checkpoints this one is going to save.
        same = checkpoint(run, done)
        old = checkpoint(run, newest)
        old.rename(run / f"dropped_{old.name}" if same.exists() else same)
    return done


def controller(run, iterations, resume):
    settings = run / SETTINGS_NAME if resume else SETTINGS
    config = configure(iterations, settings, (run / MESSAGE_NAME).read_text())
    if resume:
        # In the checkpoint already, and their paths don't start from the run's folder.
        config.database.island_initial_programs = []
    return OpenEvolve(
        initial_program_path=str(SEED),
        evaluation_file=str(SCORER),
        config=config,
        output_dir=str(run),
    )


async def until_stopped(evolution, iterations):
    """Runs the iterations, but ends once the client refuses to make more calls.

    Left alone, OpenEvolve would count every iteration that is left as a failed one. It
    handles results in order, so programs bought before the refusal have been scored.
    """
    running = asyncio.create_task(evolution.run(iterations))
    while not running.done():
        await asyncio.sleep(0.2)
        workers = evolution.parallel_controller
        if workers and Stopped.MARK in (workers.last_iteration_error or ""):
            workers.request_shutdown()
    try:
        await running
    except EvolutionFailedError as e:
        print(e)  # no program at all, and `stop` may say why


def evolve(run, iterations, resume=False):
    """Returns whether the run got to its last iteration."""
    done = rewind(run) if resume else 0
    evolution = controller(run, iterations, resume)
    if resume:
        evolution.database.load(str(checkpoint(run, done)))
        # Where `run` starts if the database holds programs.
        evolution.database.last_iteration = done + 1
        print(f"resuming after iteration {done}")
    asyncio.run(until_stopped(evolution, iterations - done))
    done = finished(run)
    if not checkpoint(run, done).exists():
        evolution.database.save(str(checkpoint(run, done)), done)
    return done >= iterations


def summarize(run):
    """What SPEC §9.5 asks for: cost per iteration, and how far candidates got."""
    calls = read_lines(run / "calls.jsonl")
    trace = read_lines(run / TRACE)
    failures = read_lines(run / FAILURES)
    iterations = len(trace) + len(failures)
    cost = sum(call["cost_usd"] for call in calls)
    print(f"{iterations} iterations, {len(calls)} calls, ${cost:.2f} at list prices")
    if (run / "stop").exists():
        print(f"stopped: {(run / 'stop').read_text().strip()}")
    failed = Counter(call.get("error", "unknown") for call in calls if not call["ok"])
    for error, count in failed.most_common():
        print(f"{count} calls failed: {error[:200]}")
    if not trace:
        return
    print(f"per iteration: ${cost / iterations:.3f}")
    answered = [call for call in calls if call["ok"]]
    for key in ["prompt_tokens", "completion_tokens", "seconds"]:
        print(f"  mean {key} per call: {mean(c[key] for c in answered):.0f}")

    children = [step["child_metrics"] for step in trace]
    reached = Counter(int(child["stage"]) for child in children)
    print(f"no program to score: {len(failures)}")
    # Without what differs each time, such as a length.
    reasons = Counter(failure["error"].split(" (")[0][:100] for failure in failures)
    for reason, count in reasons.most_common():
        print(f"  {count} times: {reason}")
    print(f"rejected before any score: {reached[0]}")
    for number, stage in enumerate(evaluator.STAGES, 1):
        count = sum(
            n for reached_stage, n in reached.items() if reached_stage >= number
        )
        print(f"scored in stage {number} ({stage.split}): {count}")
    spent = [
        sum(stage.get("seconds", 0) for stage in record["stages"])
        for record in read_lines(run / "evaluations.jsonl")
    ]
    print(f"mean seconds to score a program: {mean(spent):.0f}")

    print("\nby model:")
    for model in sorted({call["model"] for call in answered}):
        wrote = [
            step["child_metrics"]
            for step in trace
            if step["metadata"]["llm_model"] == model
        ]
        costs = [call["cost_usd"] for call in answered if call["model"] == model]
        last = sum(child["stage"] == len(evaluator.STAGES) for child in wrote)
        best = max((child["combined_score"] for child in wrote), default=0)
        print(
            f"  {model}: ${mean(costs):.2f} per call, {len(wrote)} programs, "
            f"{last} in the last stage, best {best:.4f}"
        )

    print("\nbest programs:")
    for child in sorted(children, key=lambda c: -c["combined_score"])[:5]:
        words = f"W {child['words']:+.4f}, " if "words" in child else ""
        print(
            f"  {child['combined_score']:.4f} in stage {child['stage']:.0f}: "
            f"J {child.get('j', 0):+.4f}, {words}"
            f"harmed {child.get('harm_rate', 0):.0%}, "
            f"gain {child['mean_gain_db']:+.1f} dB"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", type=Path)
    parser.add_argument("--iterations", type=int, default=20, help="of the whole run")
    parser.add_argument("--budget-usd", type=float, default=10.0, help="as above")
    parser.add_argument("--resume", action="store_true", help="go on with a run")
    parser.add_argument("--summary", action="store_true", help="only report on a run")
    args = parser.parse_args()
    run = args.run.resolve()
    if args.summary:
        return summarize(run)
    if args.resume:
        if not (run / SETTINGS_NAME).exists():
            parser.error(f"{run} has no {SETTINGS_NAME}, so it can't be resumed")
        if not (run / evaluator.CLEAN_NAME).exists():
            # Up to commit 767f3c8, which can still resume them.
            parser.error(f"{run} was scored by J alone, and new scores count words too")
        if finished(run) >= args.iterations:
            parser.error(f"{run} already has {finished(run)} iterations")
        if spent(run / "calls.jsonl") >= args.budget_usd:
            parser.error(f"{run} already cost ${spent(run / 'calls.jsonl'):.2f}")
    elif run.exists():
        parser.error(f"{run} exists; choose another folder or --resume")

    os.environ[RUN_VARIABLE] = str(run)
    os.environ[BUDGET_VARIABLE] = str(args.budget_usd)
    if args.resume:
        check_sandbox(run)
        (run / "stop").unlink(missing_ok=True)
    else:
        prepare(run)
    complete = evolve(run, args.iterations, args.resume)
    summarize(run)
    words.decide(run)
    if not complete:
        print(
            f"\nSTOPPED EARLY, after {finished(run)} of {args.iterations} iterations. "
            "Go on with --resume and the same iterations and budget, or higher ones."
        )
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())
