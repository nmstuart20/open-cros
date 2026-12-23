"""Tune the constants of a candidate by ordinary search, to make B4 (SPEC §8).

    uv run tune.py ../candidates/b3_gate.rs ../candidates/b4_tuned_gate.rs \\
        --scenes ../cache/rank.jsonl

Every trial is a real candidate: its constants are rewritten and it goes through the
same gate, runner and scorer as any other. Trials use the first few scenes of each
template. The best ones are then compared on all scenes, and the winner is written out.
"""

import argparse
import json
import re
import shutil
import subprocess
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import optuna

from score import METRICS, NORMAL_HEARING, score_runs

LAB = Path(__file__).resolve().parent.parent


def suggest(trial):
    """Values for the constants in b3_gate.rs, as written in the source."""
    open_db = trial.suggest_float("OPEN_DB", -8.0, 6.0, step=0.25)
    width_db = trial.suggest_float("width_db", 0.25, 8.0, step=0.25)
    values = {
        "OPEN_DB": open_db,
        "CLOSED_DB": open_db + width_db,
        "OPEN_GAIN": trial.suggest_float("OPEN_GAIN", 0.0, 6.0, step=0.05),
        "CLOSED_GAIN": trial.suggest_float("CLOSED_GAIN", 0.0, 1.0, step=0.02),
        "FLOOR_RISE_DB_PER_S": trial.suggest_float(
            "FLOOR_RISE_DB_PER_S", 1.0, 60.0, log=True
        ),
        "GAIN_SMOOTHING_MS": trial.suggest_float(
            "GAIN_SMOOTHING_MS", 5.0, 500.0, log=True
        ),
    }
    return {name: round(value, 3) for name, value in values.items()}


# B3 as written, and two stronger settings that only open when the good side is noisier.
START = [
    start | {"FLOOR_RISE_DB_PER_S": 5.0, "GAIN_SMOOTHING_MS": 50.0}
    for start in [
        {"OPEN_DB": 0.0, "width_db": 3.0, "OPEN_GAIN": 1.0, "CLOSED_GAIN": 0.1},
        {"OPEN_DB": -2.0, "width_db": 1.0, "OPEN_GAIN": 1.0, "CLOSED_GAIN": 0.0},
        {"OPEN_DB": -2.0, "width_db": 1.0, "OPEN_GAIN": 3.0, "CLOSED_GAIN": 0.0},
    ]
]


def with_constants(source, values):
    """Rewrites `const NAME: f32 = ...;` for each value."""
    for name, value in values.items():
        pattern = rf"(const {name}: f32 = )[^;]+;"
        source, count = re.subn(pattern, rf"\g<1>{float(value)!r};", source)
        if count != 1:
            raise ValueError(f"expected one constant named {name}, found {count}")
    return source


def first_of_each_template(manifests, count):
    lines = manifests.read_text().splitlines()
    return [line for line in lines if json.loads(line)["index"] < count]


@dataclass
class Bench:
    """Scores candidates on one set of scenes."""

    scenes: Path
    work: Path
    cache: Path
    pool: ProcessPoolExecutor
    crosim: Path

    def __post_init__(self):
        self.unaided = self.work / "unaided"
        self._crosim("unaided", *self._scene_args(self.unaided))
        self._score(self.unaided)

    def evaluate(self, name, source):
        """Returns the metrics from `crosim report` for one candidate."""
        candidate = self.work / f"{name}.rs"
        candidate.write_text(source)
        run = self.work / name
        self._crosim("run", candidate, *self._scene_args(run))
        self._score(run)
        shared = ["--scenes", self.scenes, "--unaided", self.unaided]
        report = self._crosim("report", run, *shared, "--json")
        # The scores are kept. The audio would fill the disk.
        for wav in run.glob("*.wav"):
            wav.unlink()
        return json.loads(report)[0]["metrics"]

    def _scene_args(self, out):
        return ["--scenes", self.scenes, "--cache", self.cache, "--out", out]

    def _score(self, run):
        score_runs([run], self.cache, METRICS, NORMAL_HEARING, self.pool)

    def _crosim(self, *args):
        done = subprocess.run(
            [self.crosim, *args], capture_output=True, text=True, check=False
        )
        if done.returncode:
            raise RuntimeError(f"crosim {args[0]} failed: {done.stderr}")
        return done.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("candidate", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--scenes", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=LAB / "cache/scenes")
    parser.add_argument("--work", type=Path, default=LAB / "cache/tune")
    parser.add_argument("--trials", type=int, default=80)
    parser.add_argument("--per-template", type=int, default=12)
    parser.add_argument("--finalists", type=int, default=6)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args()

    source = args.candidate.read_text()
    if args.work.exists():
        parser.error(f"{args.work} exists; move it away or choose another --work")
    (args.work / "trials").mkdir(parents=True)
    (args.work / "finals").mkdir()
    # A copy, so that rebuilding crosim can't change the rules halfway.
    crosim = args.work / "crosim"
    shutil.copy2(LAB / "target/release/crosim", crosim)
    few = args.work / "few.jsonl"
    lines = first_of_each_template(args.scenes, args.per_template)
    few.write_text("\n".join(lines) + "\n")
    log = (args.work / "log.jsonl").open("w")

    with ProcessPoolExecutor(args.jobs) as pool:
        bench = Bench(few, args.work / "trials", args.cache, pool, crosim)
        tried = {}

        def objective(trial):
            values = suggest(trial)
            key = json.dumps(values)
            if key not in tried:
                tried[key] = bench.evaluate(
                    f"{trial.number:03}", with_constants(source, values)
                )
            metrics = tried[key]
            record = {"trial": trial.number, "values": values, "metrics": metrics}
            log.write(json.dumps(record) + "\n")
            log.flush()
            return metrics["haspi"]["j"]

        sampler = optuna.samplers.TPESampler(seed=args.seed, n_startup_trials=20)
        study = optuna.create_study(direction="maximize", sampler=sampler)
        for start in START:
            study.enqueue_trial(start)
        study.optimize(objective, n_trials=args.trials)

        def score_of(key):
            return tried[key]["haspi"]["j"]

        finalists = sorted(tried, key=score_of, reverse=True)[: args.finalists]
        shutil.rmtree(args.work / "trials/unaided")
        bench = Bench(args.scenes, args.work / "finals", args.cache, pool, crosim)
        finals = []
        for i, key in enumerate(finalists):
            tuned = with_constants(source, json.loads(key))
            metrics = bench.evaluate(f"final-{i}", tuned)
            finals.append((metrics["haspi"]["j"], score_of(key), tuned, key))
            record = {"final": i, "values": json.loads(key), "metrics": metrics}
            log.write(json.dumps(record) + "\n")
            log.flush()

    best = max(finals, key=lambda final: final[0])
    for j, few_j, _, key in finals:
        print(f"J {j:+.4f} on all scenes, {few_j:+.4f} on the few: {key}")
    args.out.write_text(best[2])
    print(f"wrote {args.out} with J {best[0]:+.4f}")


if __name__ == "__main__":
    main()
