"""Compute the room responses that training mixes its scenes from (SPEC §9.6).

    uv run responses.py ../cache/train.jsonl ../data/train/responses

The manifests come from `crosim gen` with `--split train`. Only their rooms, positions and
levels are used here: `train.py` puts new speech in them every time. Rendering finished
scenes instead would take far more disk space for far less variety.
"""

import argparse
import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pyroomacoustics as pra

from render import DEFAULT_HEAD, DEFAULT_MICS, load_head, room_responses

# Where each response is heard.
PLACES = ["center", "ear_good", "mic_good", "mic_deaf"]


def placed_sources(scene):
    return [scene["target"], *scene.get("more_targets", []), *scene["noise"]]


def scene_responses(line, head_path, mics_path):
    """For each source, a (place, sample) response and when its direct sound reaches the
    good ear."""
    scene = json.loads(line)
    head = load_head(head_path, scene["head_sha256"])
    mics = load_head(mics_path, scene["mics_sha256"])
    absorption, max_order = pra.inverse_sabine(scene["rt60_s"], scene["room_m"])
    room = (scene["room_m"], absorption, max_order, scene["listener_m"])
    deaf, good, center = (0, 1, 2) if scene["deaf_side"] == "left" else (1, 0, 2)

    found = []
    for placed in placed_sources(scene):
        place = {"source": placed["position_m"], "longest_s": scene["rt60_s"]}
        ears, arrival = room_responses(head, *room, **place)
        at_mics, _ = room_responses(mics, *room, **place)
        samples = min(ears.shape[-1], at_mics.shape[-1])
        heard = [ears[center], ears[good], at_mics[good], at_mics[deaf]]
        response = np.stack([x[:samples] for x in heard]).astype(np.float32)
        found.append((response, int(arrival[good])))
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scenes", type=Path)
    parser.add_argument("out", type=Path, help="folder for the results")
    parser.add_argument("--head", type=Path, default=DEFAULT_HEAD)
    parser.add_argument("--mics", type=Path, default=DEFAULT_MICS)
    parser.add_argument("--jobs", type=int, default=max(1, os.cpu_count() - 2))
    args = parser.parse_args()

    lines = args.scenes.read_text().splitlines()
    args.out.mkdir(parents=True, exist_ok=True)
    index = []
    offset = 0
    with (
        ProcessPoolExecutor(args.jobs) as pool,
        (args.out / "responses.f32").open("wb") as file,
    ):
        repeat = [[path] * len(lines) for path in (args.head, args.mics)]
        done = pool.map(scene_responses, lines, *repeat, chunksize=4)
        for line, found in zip(lines, done, strict=True):
            sources = []
            for response, arrival in found:
                file.write(response.tobytes())
                sources.append(
                    {"offset": offset, "samples": response.shape[1], "arrival": arrival}
                )
                offset += response.size
            index.append(json.dumps({"scene": json.loads(line), "responses": sources}))
    # Written last, so that a folder with an index is complete.
    (args.out / "index.jsonl").write_text("\n".join(index) + "\n")
    print(f"{len(index)} rooms, {offset * 4 / 1e9:.1f} GB")


if __name__ == "__main__":
    main()
