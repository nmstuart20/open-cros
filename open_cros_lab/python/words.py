"""Decides which programs of an evolution run are better than B6 (SPEC §7.5).

    uv run words.py ../cache/evolve/long --finalists 5

HASPI and Whisper chose these programs, and a program can learn to please both without
being clearer. So one counts as better than B6 only if it has a higher score and Parakeet, a
recognizer that no score uses, gets at least as many words right with it. `evolve.py` counts
B6's words before it buys anything, and ends with this comparison.
"""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import evaluator
from bench import LAB, Bench, remove_audio

B6 = LAB / "candidates/b6_network.rs"
BASELINE = "b6"
# All 748 scenes of both, as in SPEC §7.5: words differ far more by chance than HASPI does.
SPLITS = ["screen", "rank"]
FINALISTS = 5
RECOGNIZER = "parakeet"


def folder(run):
    return run / "words"


def prepare(run):
    """Fixes the scenes and B6, and counts its words."""
    words = folder(run)
    words.mkdir()
    lines = [(LAB / f"cache/{split}.jsonl").read_text() for split in SPLITS]
    (words / "scenes.jsonl").write_text("".join(lines))
    (words / f"{BASELINE}.rs").write_text(B6.read_text())
    recognize(run, {BASELINE: B6.read_text()})


def recognize(run, programs):
    """Plays the programs, by name, and returns how many words are right with each."""
    words = folder(run)
    bench = Bench(
        scenes=words / "scenes.jsonl",
        work=words,
        cache=LAB / "cache/scenes",
        pool=None,  # nothing is scored
        crosim=run / "crosim",
        sandbox=True,
        weights=(run / evaluator.WEIGHTS_NAME).read_bytes(),
    )
    played = [bench.play(name, source) for name, source in programs.items()]
    counts = words / "counts.json"
    script = LAB / "python/recognize.py"
    command = ["uv", "run", "--script", script, bench.scenes, words, *programs]
    subprocess.run(
        [*command, "--cache", bench.cache, "--json", counts]
        + ["--recognizer", RECOGNIZER],
        check=True,
    )
    for run_folder in played:
        remove_audio(run_folder)
    return json.loads(counts.read_text())


def finalists(records, baseline, count):
    """The best programs with a higher score than B6, best first, and each only once."""
    digest = hashlib.sha256(baseline.encode()).hexdigest()
    scores = {
        record["sha256"]: record["metrics"]["combined_score"] for record in records
    }
    if digest not in scores:
        raise ValueError("this run did not score B6")
    better = {
        record["sha256"]: record
        for record in records
        if scores[record["sha256"]] > scores[digest]
    }
    return sorted(better.values(), key=lambda r: -scores[r["sha256"]])[:count]


def verdicts(best, counts):
    """Adds the words to each finalist, and whether it counts as better than B6."""
    needed = counts[BASELINE]["right"]
    return [
        {
            "sha256": record["sha256"],
            "j": record["metrics"]["j"],
            "words_score": record["metrics"].get("words"),
            "harm_rate": record["metrics"]["harm_rate"],
            **counts[name(record)],
            "better_than_b6": counts[name(record)]["right"] >= needed,
        }
        for record in best
    ]


def name(record):
    return record["sha256"][:12]


def decide(run, count=FINALISTS):
    """Compares the best programs with B6, prints the result and writes `verdict.json`."""
    log = (run / "evaluations.jsonl").read_text()
    records = [json.loads(line) for line in log.splitlines()]
    baseline = (folder(run) / f"{BASELINE}.rs").read_text()
    best = finalists(records, baseline, count)
    results = []
    if best:
        programs = {BASELINE: baseline} | {name(r): r["source"] for r in best}
        counts = recognize(run, programs)
        results = verdicts(best, counts)
        b6 = counts[BASELINE]
        print(f"\nB6 gets {b6['right']} of {b6['words']} words right.")
    else:
        print("\nNo program scores higher than B6.")
    for result in results:
        low, high = result["change_points"]
        print(
            f"  {result['sha256'][:12]}: J {result['j']:+.4f}, "
            f"{result['right'] - b6['right']:+d} words "
            f"({low:+.1f} to {high:+.1f} points): "
            + ("better than B6" if result["better_than_b6"] else "not better")
        )
    (run / "verdict.json").write_text(json.dumps(results, indent=1) + "\n")
    winners = [result for result in results if result["better_than_b6"]]
    if winners:
        print(f"best: {folder(run) / winners[0]['sha256'][:12]}.rs")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", type=Path, help="folder from evolve.py")
    parser.add_argument("--finalists", type=int, default=FINALISTS)
    args = parser.parse_args()
    decide(args.run.resolve(), args.finalists)


if __name__ == "__main__":
    main()
