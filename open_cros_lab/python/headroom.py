"""Compare a baseline with the filtering ceiling, for the go/no-go rule in SPEC §8.

    uv run headroom.py --scenes ../cache/screen.jsonl --runs ../cache/runs/screen \\
        --baseline b4_tuned_gate --chart ../reports/headroom.svg

Prints Markdown and draws the improvement per stratum with 95% intervals.
"""

import argparse
import hashlib
import json
from pathlib import Path

import matplotlib as mpl
import numpy as np

mpl.use("svg")
import matplotlib.pyplot as plt

GO_ABOVE = 0.05  # SPEC §8
RESAMPLES = 10_000

STRATA = {
    "good_noise_deaf": "Talker good side, noise deaf side",
    "deaf_noise_good": "Talker deaf side, noise good side",
    "front_noise_deaf": "Talker front, noise deaf side",
    "front_noise_good": "Talker front, noise good side",
    "front_diffuse": "Talker front, noise all around",
    "deaf_quiet": "Talker deaf side, quiet",
    "front_quiet": "Talker front, quiet",
}

# Slots 1 to 3 of the validated palette, on white.
COLORS = ["#257de0", "#f47230", "#00b894"]
INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"


def haspi(run):
    scenes = json.loads((run / "scores.json").read_text())["scenes"]
    return {scene: scores["haspi"] for scene, scores in scenes.items()}


def deltas_by_stratum(manifests, run, reference):
    """Paired improvement of `run` over `reference`, in scene order."""
    ours, theirs = haspi(run), haspi(reference)
    deltas = {stratum: [] for stratum in STRATA}
    for line in manifests.read_text().splitlines():
        scene = hashlib.sha256(line.encode()).hexdigest()
        deltas[json.loads(line)["stratum"]].append(ours[scene] - theirs[scene])
    return {stratum: np.array(values) for stratum, values in deltas.items()}


def resampled_means(values, rng):
    picks = rng.integers(len(values), size=(RESAMPLES, len(values)))
    return values[picks].mean(axis=1)


def interval(means):
    return np.percentile(means, [2.5, 97.5])


def overall(deltas, rng):
    """Mean over strata, with an interval from resampling within each stratum."""
    means = np.mean([resampled_means(v, rng) for v in deltas.values()], axis=0)
    return np.mean([v.mean() for v in deltas.values()]), interval(means)


def draw(series, path):
    """`series` maps a name to its deltas by stratum."""
    plt.rcParams.update({"font.family": "sans-serif", "font.size": 10})
    # Fixed ids and no date, so that the same data gives the same file.
    plt.rcParams.update({"svg.hashsalt": "headroom", "svg.fonttype": "path"})
    figure, axes = plt.subplots(figsize=(8.6, 5.4), layout="constrained")
    rng = np.random.default_rng(0)
    for i, ((name, deltas), color) in enumerate(
        zip(series.items(), COLORS, strict=True)
    ):
        rows = np.arange(len(STRATA)) + (i - 1) * 0.22
        means = np.array([deltas[s].mean() for s in STRATA])
        ends = np.array([interval(resampled_means(deltas[s], rng)) for s in STRATA])
        axes.hlines(rows, ends[:, 0], ends[:, 1], color=color, linewidth=2)
        axes.scatter(
            means, rows, s=64, color=color, edgecolor="white", linewidth=1.5, zorder=3
        )
        axes.scatter([], [], s=64, color=color, label=name)

    axes.axvline(0, color=INK, linewidth=1.2, zorder=1)
    axes.set_yticks(range(len(STRATA)), STRATA.values(), color=INK)
    axes.invert_yaxis()
    axes.xaxis.set_major_formatter(lambda x, _: f"{x:+.1f}" if abs(x) > 1e-9 else "0")
    axes.grid(axis="x", color=GRID, linewidth=1)
    axes.set_axisbelow(True)
    axes.tick_params(length=0, colors=MUTED)
    axes.tick_params(axis="y", colors=INK)
    axes.spines[:].set_visible(False)
    axes.set_xlabel(
        "Change in predicted speech understanding, compared with no device "
        "(HASPI, 0 to 1)",
        color=MUTED,
    )
    figure.legend(
        loc="outside upper left",
        ncols=3,
        frameon=False,
        labelcolor=INK,
        handletextpad=0.3,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, metadata={"Date": None}, facecolor="white")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenes", type=Path, required=True)
    parser.add_argument("--runs", type=Path, required=True, help="folder of runs")
    parser.add_argument("--baseline", default="b4_tuned_gate")
    parser.add_argument("--chart", type=Path, required=True)
    args = parser.parse_args()

    unaided, baseline = args.runs / "unaided", args.runs / args.baseline
    ceiling, plain = args.runs / "o2_ideal_mask", args.runs / "b2_plain_cros"
    series = {
        name: deltas_by_stratum(args.scenes, run, unaided)
        for name, run in [
            ("Plain CROS (B2)", plain),
            ("Tuned gate (B4)", baseline),
            ("Ideal filtering, cheats (O2)", ceiling),
        ]
    }
    draw(series, args.chart)

    names = list(series)
    print(f"| Stratum | {' | '.join(names)} |\n|{' --- |' * (len(names) + 1)}")
    for stratum in STRATA:
        cells = [f"{deltas[stratum].mean():+.3f}" for deltas in series.values()]
        print(f"| `{stratum}` | {' | '.join(cells)} |")
    rng = np.random.default_rng(0)
    for name, deltas in series.items():
        mean, (low, high) = overall(deltas, rng)
        print(f"\n{name}: mean {mean:+.3f} (95% interval {low:+.3f} to {high:+.3f})")

    gap, (low, high) = overall(deltas_by_stratum(args.scenes, ceiling, baseline), rng)
    verdict = "GO" if gap >= GO_ABOVE else "NO-GO"
    print(
        f"\nO2 is {gap:+.3f} above {args.baseline} (95% interval {low:+.3f} to "
        f"{high:+.3f}). The rule needs {GO_ABOVE}. {verdict}"
    )


if __name__ == "__main__":
    main()
