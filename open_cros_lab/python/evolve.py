"""Run OpenEvolve on the hearing problem and report what it cost (SPEC §9).

    uv run evolve.py ../cache/evolve/pilot --iterations 20 --budget-usd 10
    uv run evolve.py ../cache/evolve/pilot --summary

The folder ends up with every prompt, response, program, score and call. It must not exist
yet. Needs the sandbox image (`Containerfile`), `claude` signed in and B6's weights
(`train.py`). Ends by comparing the best programs with B6 by words right (`words.py`).
"""

import argparse
import asyncio
import json
import os
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from statistics import mean

from openevolve import OpenEvolve
from openevolve.config import load_config

import evaluator
import words
from bench import LAB, first_of_each_template
from claude_client import BUDGET_VARIABLE, RUN_VARIABLE, ClaudeClient

# Island 0 starts here, and the others as `evolve/config.yaml` says.
SEED = words.B6
# From `train.py`, for all programs in the run. Not in git, so it may be missing.
WEIGHTS = SEED.with_suffix(".weights")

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
them. If it does, they count toward the 128 KiB of constants.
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
    # Before anything is bought: the sandbox works and matches this crosim.
    gate = [run / "crosim", "gate", "--sandbox", SEED]
    subprocess.run(gate, check=True)
    for stage in evaluator.STAGES:
        folder = run / "stages" / stage.split
        folder.mkdir(parents=True)
        lines = first_of_each_template(
            LAB / f"cache/{stage.split}.jsonl", stage.per_template
        )
        (folder / "scenes.jsonl").write_text("\n".join(lines) + "\n")
        evaluator.bench(run, stage).prepare()
    words.prepare(run)


def configure(iterations, weights=b""):
    config = load_config(LAB / "evolve/config.yaml")
    config.max_iterations = iterations
    message = system_message(weights)
    config.prompt.system_message = message
    config.prompt.island_system_messages = [message + RESEARCH] * RESEARCH_ISLANDS
    for model in config.llm.models + config.llm.evaluator_models:
        model.init_client = ClaudeClient
    return config


def read_lines(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def summarize(run):
    """What SPEC §9.5 asks for: cost per iteration, and how far candidates got."""
    calls = read_lines(run / "calls.jsonl")
    trace = read_lines(run / "evolution_trace.jsonl")
    failures = read_lines(run / "evolution_trace_failures.jsonl")
    iterations = len(trace) + len(failures)
    cost = sum(call["cost_usd"] for call in calls)
    print(f"{iterations} iterations, {len(calls)} calls, ${cost:.2f} at list prices")
    if not trace:
        return
    print(f"per iteration: ${cost / iterations:.3f}")
    answered = [call for call in calls if call["ok"]]
    for key in ["prompt_tokens", "completion_tokens", "seconds"]:
        print(f"  mean {key} per call: {mean(c[key] for c in answered):.0f}")

    children = [step["child_metrics"] for step in trace]
    reached = Counter(int(child["stage"]) for child in children)
    print(f"no program to score: {len(failures)}")
    for failure in failures:
        print(f"  {failure['error'][:100]}")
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

    print("\nbest programs:")
    for child in sorted(children, key=lambda c: -c["combined_score"])[:5]:
        print(
            f"  {child['combined_score']:.4f} in stage {child['stage']:.0f}: "
            f"J {child.get('j', 0):+.4f}, harmed {child.get('harm_rate', 0):.0%}, "
            f"gain {child['mean_gain_db']:+.1f} dB"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", type=Path)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--budget-usd", type=float, default=10.0)
    parser.add_argument("--summary", action="store_true", help="only report on a run")
    args = parser.parse_args()
    run = args.run.resolve()
    if args.summary:
        return summarize(run)
    if run.exists():
        parser.error(f"{run} exists; choose another folder")

    os.environ[RUN_VARIABLE] = str(run)
    os.environ[BUDGET_VARIABLE] = str(args.budget_usd)
    prepare(run)
    controller = OpenEvolve(
        initial_program_path=str(SEED),
        evaluation_file=str(LAB / "python/evaluator.py"),
        config=configure(args.iterations, (run / evaluator.WEIGHTS_NAME).read_bytes()),
        output_dir=str(run),
    )
    asyncio.run(controller.run())
    summarize(run)
    words.decide(run)


if __name__ == "__main__":
    main()
