"""Puts one candidate through the gate, the runner and the scorer, for `tune.py` and
`evaluator.py`."""

import json
import subprocess
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from score import METRICS, NORMAL_HEARING, score_runs

LAB = Path(__file__).resolve().parent.parent
# Longer than the sandbox's own limit, so that this only ends a stuck `crosim`.
TIMEOUT_S = 660


class Rejected(Exception):
    """The candidate broke a rule. The text is safe to show to whoever wrote it."""


def first_of_each_template(manifests, count):
    lines = manifests.read_text().splitlines()
    return [line for line in lines if json.loads(line)["index"] < count]


def remove_audio(run):
    """What was measured is kept. The audio would fill the disk."""
    for wav in run.glob("*.wav"):
        wav.unlink()


@dataclass
class Bench:
    """Scores candidates on one set of scenes."""

    scenes: Path
    work: Path
    cache: Path
    pool: ProcessPoolExecutor
    crosim: Path
    metrics: tuple = tuple(METRICS)
    sandbox: bool = False
    # What every candidate sees as `crate::WEIGHTS`.
    weights: bytes = b""

    @property
    def unaided(self):
        return self.work / "unaided"

    def prepare(self):
        """Scores hearing without a device, which every candidate is compared with."""
        self._crosim("unaided", *self._scene_args(self.unaided))
        self._score(self.unaided)

    def play(self, name, source):
        """Writes what the good ear hears in every scene, and returns the folder."""
        candidate = self.work / f"{name}.rs"
        candidate.write_text(source)
        candidate.with_suffix(".weights").write_bytes(self.weights)
        run = self.work / name
        place = ["--sandbox"] if self.sandbox else []
        self._crosim("run", candidate, *place, *self._scene_args(run))
        return run

    def evaluate(self, name, source):
        """Returns the metrics from `crosim report` and what the gate measured."""
        run = self.play(name, source)
        self._score(run)
        shared = ["--scenes", self.scenes, "--unaided", self.unaided]
        report = self._crosim(
            "report", run, *shared, "--json", "--metrics", *self.metrics
        )
        remove_audio(run)
        facts = json.loads((run / "run.json").read_text())
        return json.loads(report)[0]["metrics"], facts

    def _scene_args(self, out):
        return ["--scenes", self.scenes, "--cache", self.cache, "--out", out]

    def _score(self, run):
        score_runs([run], self.cache, self.metrics, NORMAL_HEARING, self.pool)

    def _crosim(self, *args):
        done = subprocess.run(
            [self.crosim, *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=TIMEOUT_S,
        )
        if done.returncode == 1 and args[0] == "run":
            raise Rejected(done.stderr.strip())
        if done.returncode:
            raise RuntimeError(f"crosim {args[0]} failed: {done.stderr}")
        return done.stdout
