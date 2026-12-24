"""Scores one candidate for OpenEvolve, in stages (SPEC §7.3, §9.3).

`evolve.py` prepares the run folder and names it in `CROS_EVOLVE_RUN`. By hand:

    CROS_EVOLVE_RUN=../cache/evolve/pilot uv run evaluator.py ../candidates/b3_gate.rs

The stages are here and not in OpenEvolve's cascade, which would put tracebacks with this
computer's file paths into the next prompt.
"""

import argparse
import hashlib
import json
import math
import os
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from openevolve.evaluation_result import EvaluationResult

from bench import LAB, Bench, Rejected
from claude_client import RUN_VARIABLE, stop

JOBS = 6
# In the run folder, and empty in a run without one. Programs change, but this doesn't.
WEIGHTS_NAME = "seed.weights"
# In the run folder too: what Whisper hears in the clean speech of the last stage.
CLEAN_NAME = "clean_words.json"

# Rule 2 in SPEC §1.
HARM_LIMIT = 0.15
# Compiler output beyond this repeats itself.
MAX_ERROR_CHARS = 4000

# Feature values of a candidate that never ran, and the lowest gain worth telling apart.
# Zero would stretch the grid that OpenEvolve lays over the real values.
LEAST_LOG2_INSTRUCTIONS = 8.0
LEAST_GAIN_DB = -30.0


@dataclass(frozen=True)
class Stage:
    split: str
    # Scenes from each template.
    per_template: int
    # Scores run from `base` to `base + width`. Later stages always score higher.
    base: float
    width: float
    # Lowest J that goes on to the next stage.
    needed: float
    shows_scenes: bool = True
    # Whether a speech recognizer listens too.
    listens: bool = False


STAGES = [
    Stage("screen", 9, 0.10, 0.20, -0.01, shows_scenes=False),
    Stage("select", 7, 0.40, 0.20, 0.0),
    Stage("rank", 36, 0.70, 0.30, -math.inf, listens=True),
]
# The last stage, for a candidate that harms too many scenes. It lies between the bands
# of the last two stages.
HARMFUL_BASE, HARMFUL_WIDTH = 0.60, 0.10

# Silence has a J of 0, which is hard to beat, so nearly silent programs would take over.
# Below this level, a program that doesn't gain anything either ranks below all others.
QUIET_DB = -20.0
QUIET_NEEDS_J = 0.01
QUIET_BASE, QUIET_WIDTH = 0.05, 0.05

# HASPI rates B6 as high as a filter that is told where the speech is, though a recognizer
# understands far less with B6. So the last stage counts both, about equally: B6 has a J of
# 0.21 and makes the right words 0.063 more probable.
WORDS_SCALE = 3.0


def fitness(j, words=None):
    """What the bands of a stage are filled by. Silence is 0. `words` is how much more
    probable the right words got (`confidence.py`), in a stage that listens."""
    return j if words is None else (j + WORDS_SCALE * words) / 2


def is_idle(j, mean_gain_db):
    return mean_gain_db < QUIET_DB and j < QUIET_NEEDS_J


def combined_score(stage, j, harm_rate, mean_gain_db, words=None):
    u = min(max((fitness(j, words) + 1) / 2, 0.0), 1.0)
    if is_idle(j, mean_gain_db):
        return QUIET_BASE + QUIET_WIDTH * u
    if stage is STAGES[-1] and harm_rate > HARM_LIMIT:
        return HARMFUL_BASE + HARMFUL_WIDTH * u
    return stage.base + stage.width * u


def run_folder():
    return Path(os.environ[RUN_VARIABLE])


@lru_cache
def pool():
    """Kept between candidates, because starting it takes seconds."""
    return ProcessPoolExecutor(JOBS)


def bench(run, stage, work=None):
    return Bench(
        scenes=run / "stages" / stage.split / "scenes.jsonl",
        work=work or run / "stages" / stage.split,
        cache=LAB / "cache/scenes",
        pool=pool(),
        crosim=run / "crosim",
        metrics=("haspi",),
        sandbox=True,
        weights=(run / WEIGHTS_NAME).read_bytes(),
        clean=run / CLEAN_NAME if stage.listens else None,
    )


def feedback(stage, haspi, facts, score, source, whisper=None):
    """What the model is told. Nothing that identifies a scene or this computer."""
    number = STAGES.index(stage) + 1
    lines = [
        f"Reached stage {number} of {len(STAGES)}. combined_score {score:.4f}",
        f"J {haspi['j']:+.4f} (0 is silence)",
        f"Mean improvement {haspi['mean_delta']:+.4f}",
        f"{haspi['harm_rate']:.0%} of scenes made worse (limit {HARM_LIMIT:.0%})",
    ]
    if whisper:
        words = whisper["mean_delta"]
        lines += [
            f"W {words:+.4f}: how much more probable the recognizer finds the right words",
            f"F {fitness(haspi['j'], words):+.4f} = (J + 3 W) / 2, which sets the score",
        ]
    if is_idle(haspi["j"], facts["mean_gain_db"]):
        lines.append(
            f"Stopped here: almost silent (under {QUIET_DB:.0f} dB) and gains nothing, "
            "which ranks below every program that plays"
        )
    elif haspi["j"] < stage.needed:
        lines.append(f"Stopped here: the next stage needs J of {stage.needed:+.2f}")
    lines += ["", f"Mean improvement by situation{', J then W' if whisper else ''}:"]
    heard = whisper["strata"] if whisper else [None] * len(haspi["strata"])
    for s, w in zip(haspi["strata"], heard, strict=True):
        also = f", {w['delta']:+.4f}" if w else ""
        lines.append(f"  {s['stratum']}: {s['delta']:+.4f}{also}")
    if stage.shows_scenes:
        lines += ["", "Worst scenes:"]
        lines += [f"  {w['delta']:+.3f}: {w['scene']}" for w in haspi["worst"]]
    delay = facts["delay"]
    lines += [
        "",
        f"Added delay: {'silent' if delay is None else f'{delay} samples'} (limit 32)",
        f"Output level: {facts['mean_gain_db']:+.1f} dB relative to the deaf-side mic",
        f"Instructions per 1 ms block: {facts['instructions_per_block']}",
        f"State: {facts['sizes']['state']} bytes",
        # Models can't count this, and long programs were lost to the limit.
        f"Source: {len(source)} characters",
    ]
    return "\n".join(lines)


def assess(source, run):
    """Returns the metrics, the feedback and a record of every stage."""
    metrics = {
        "combined_score": 0.0,
        "log2_instructions": LEAST_LOG2_INSTRUCTIONS,
        "mean_gain_db": LEAST_GAIN_DB,
        "stage": 0.0,
    }
    text = ""
    stages = []
    with tempfile.TemporaryDirectory(dir=run) as work:
        for number, stage in enumerate(STAGES, 1):
            start = time.monotonic()
            folder = Path(work) / stage.split
            folder.mkdir()
            (folder / "unaided").symlink_to(run / "stages" / stage.split / "unaided")
            try:
                results, facts = bench(run, stage, folder).evaluate("run", source)
            except Rejected as rejected:
                # Even after passing earlier stages: it would fail on a real ear too.
                metrics |= {"combined_score": 0.0}
                text = str(rejected)[:MAX_ERROR_CHARS]
                stages.append({"split": stage.split, "rejected": text})
                break
            haspi = results["haspi"]
            whisper = results.get("whisper")
            words = whisper and whisper["mean_delta"]
            idle = is_idle(haspi["j"], facts["mean_gain_db"])
            score = combined_score(
                stage, haspi["j"], haspi["harm_rate"], facts["mean_gain_db"], words
            )
            metrics |= {
                "combined_score": score,
                "log2_instructions": max(
                    math.log2(max(facts["instructions_per_block"], 1)),
                    LEAST_LOG2_INSTRUCTIONS,
                ),
                "mean_gain_db": max(facts["mean_gain_db"], LEAST_GAIN_DB),
                "stage": float(number),
                "j": haspi["j"],
                "mean_delta": haspi["mean_delta"],
                "harm_rate": haspi["harm_rate"],
            }
            if whisper:
                metrics |= {"words": words, "fitness": fitness(haspi["j"], words)}
            text = feedback(stage, haspi, facts, score, source, whisper)
            seconds = round(time.monotonic() - start, 1)
            record = {"split": stage.split, "seconds": seconds} | results
            stages.append(record | facts)
            if idle or haspi["j"] < stage.needed:
                break
    return metrics, text, stages


def evaluate(program_path):
    """Called by OpenEvolve."""
    run = run_folder()
    source = Path(program_path).read_text()
    try:
        metrics, text, stages = assess(source, run)
    except Exception as e:
        # Our fault, not the candidate's, so it must not get a score. The client stops
        # buying programs that nothing can judge.
        stop(run, f"the evaluator failed: {e!r}")
        raise
    record = {
        "sha256": hashlib.sha256(source.encode()).hexdigest(),
        "metrics": metrics,
        "stages": stages,
        "source": source,
    }
    with (run / "evaluations.jsonl").open("a") as log:
        log.write(json.dumps(record) + "\n")
    return EvaluationResult(metrics=metrics, artifacts={"feedback": text})


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    metrics, text, stages = assess(args.candidate.read_text(), run_folder())
    print(text)
    print(json.dumps(metrics, indent=1))
    print("seconds:", [stage.get("seconds") for stage in stages])


if __name__ == "__main__":
    main()
