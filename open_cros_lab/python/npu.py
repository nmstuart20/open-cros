"""Turns B8's network into a program for the neural units of the glasses' chip (SPEC §6.5).

    uv run npu.py ../candidates/b8_network.weights ../cache/npu \\
        --ranges ../cache/npu/ranges.jsonl --scenes ../cache/select.jsonl

The neural unit gets the matrices and the recurrent memory, one step for every 4 ms. The
spectra before it and the filters after it stay on the main processor.

- `b8_step.tflite`: one step, in 16-bit whole numbers with the 8-bit weights as they are.
  `--ranges` are scenes that the size of each signal is measured on. Use training scenes.
- `b8_step.json`: what the numbers going in and out stand for, and all that is found below.
- `u85/`, `u55/`: the same, compiled by Arm's Vela, with its estimate of the time.
- `u55/kit/`: what the kit's program in `firmware/` needs of it.

It then plays `--scenes` with that step, and compares the sound with the original's.
"""

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import flatbuffers
import numpy as np
import torch
from ai_edge_litert import schema_py_generated as tfl
from ai_edge_litert.interpreter import Interpreter, OpResolverType
from scipy.io import wavfile

from network import HOP, LEAST_DB, MOST_DB, FiveNetwork, quantize
from train import FULL_SCALE_PA, SELF_NOISE_PA

MICS = ("good", "deaf", "good_rear", "deaf_rear", "center")
FULL = 32767
# Signals may get this much larger than any in the scenes for the ranges.
HEADROOM = 1.5
CONFIG = Path(__file__).resolve().parent.parent / "assets/alif_e8_vela.ini"
UNITS = {
    "u85": ("ethos-u85-256", "Alif_E8_U85"),
    "u55": ("ethos-u55-256", "Alif_E8_U55"),
}


def any_scale(options):
    """Without this, TFLite takes 16-bit sums for ones whose scales are powers of two."""
    options.potScaleInt16 = False
    return options


class Graph:
    """Writes a TFLite file, tensor by tensor. Every signal is 16 bits around zero."""

    def __init__(self):
        self.tensors, self.operators, self.codes = [], [], []
        self.buffers = [tfl.BufferT()]

    def tensor(self, name, shape, kind, scale, data=None):
        quantization = tfl.QuantizationParametersT()
        quantization.scale = np.atleast_1d(np.asarray(scale, np.float32))
        quantization.zeroPoint = np.zeros(len(quantization.scale), np.int64)
        tensor = tfl.TensorT()
        tensor.name, tensor.shape, tensor.type = name, list(shape), kind
        tensor.quantization, tensor.hasRank = quantization, True
        tensor.buffer = 0
        if data is not None:
            buffer = tfl.BufferT()
            buffer.data = np.frombuffer(data.tobytes(), np.uint8)
            tensor.buffer = len(self.buffers)
            self.buffers.append(buffer)
        self.tensors.append(tensor)
        return len(self.tensors) - 1

    def signal(self, name, size, scale):
        return self.tensor(name, (1, size), tfl.TensorType.INT16, scale)

    def scale(self, tensor):
        return float(self.tensors[tensor].quantization.scale[0])

    def size(self, tensor):
        return self.tensors[tensor].shape[1]

    def add(self, name, inputs, size, scale, options=None, version=1):
        """One operator, and the signal that comes out."""
        code = tfl.OperatorCodeT()
        code.builtinCode = getattr(tfl.BuiltinOperator, name)
        code.deprecatedBuiltinCode, code.version = min(code.builtinCode, 127), version
        operator = tfl.OperatorT()
        operator.opcodeIndex = len(self.codes)
        self.codes.append(code)
        out = self.signal(f"{name.lower()}_{len(self.operators)}", size, scale)
        operator.inputs, operator.outputs = list(inputs), [out]
        if options is not None:
            operator.builtinOptions = options
            kind = type(options).__name__.removesuffix("T")
            operator.builtinOptionsType = getattr(tfl.BuiltinOptions, kind)
        self.operators.append(operator)
        return out

    def matrix(self, x, weights, offsets, scale, relu=False):
        """A matrix times `x`, plus `offsets`. The weights are rounded as in the file."""
        row_scales, steps = quantize(weights)
        outputs, inputs = steps.shape
        kinds = tfl.TensorType
        weights = self.tensor(
            "weights", (outputs, inputs), kinds.INT8, row_scales, steps
        )
        unit = row_scales.astype(np.float64) * self.scale(x)
        offsets = np.round(offsets / unit).astype(np.int64)
        offsets = self.tensor("offsets", (outputs,), kinds.INT64, unit, offsets)
        options = tfl.FullyConnectedOptionsT()
        options.keepNumDims = True
        options.quantizedBiasType = kinds.INT64
        if relu:
            options.fusedActivationFunction = tfl.ActivationFunctionType.RELU
        # Version 12 is the first with a scale for each row.
        return self.add(
            "FULLY_CONNECTED", (x, weights, offsets), outputs, scale, options, 12
        )

    def write(self, inputs, outputs):
        subgraph, model = tfl.SubGraphT(), tfl.ModelT()
        subgraph.tensors, subgraph.operators = self.tensors, self.operators
        subgraph.inputs, subgraph.outputs, subgraph.name = inputs, outputs, "step"
        model.version, model.description = 3, "one step of B8"
        model.operatorCodes, model.subgraphs = self.codes, [subgraph]
        model.buffers = self.buffers
        builder = flatbuffers.Builder(1 << 20)
        builder.Finish(model.Pack(builder), b"TFL3")
        return bytes(builder.Output())


def parts(network):
    """The recurrent unit's matrices, in the order reset, keep, new."""
    memory, numbers = network.memory, lambda x: x.detach().numpy()
    return [
        [numbers(x) for x in tensor.chunk(3)]
        for tensor in (
            memory.weight_ih_l0,
            memory.bias_ih_l0,
            memory.weight_hh_l0,
            memory.bias_hh_l0,
        )
    ]


@torch.no_grad()
def signals(network, features):
    """Every signal in one step whose size isn't known beforehand, for (hop, feature)."""
    from_input, input_offsets, from_memory, memory_offsets = (
        [torch.from_numpy(x) for x in found] for found in parts(network)
    )
    entered = torch.relu(network.enter(features))
    memory = network.memory(entered[None])[0][0]
    before = torch.cat([torch.zeros_like(memory[:1]), memory[:-1]])
    a = [entered @ w.T + b for w, b in zip(from_input, input_offsets)]
    b = [before @ w.T + b for w, b in zip(from_memory, memory_offsets)]
    reset = torch.sigmoid(a[0] + b[0])
    found = {"features": features, "entered": entered, "left": network.leave(memory)}
    for i, gate in enumerate(("reset", "keep", "new")):
        found[f"{gate}_input"], found[f"{gate}_memory"] = a[i], b[i]
        found[f"{gate}_sum"] = a[i] + (reset * b[i] if gate == "new" else b[i])
    return found


def step(network, ranges):
    """One step as a TFLite file: features and memory in, gains and new memory out. Also
    what one means in each of these signals."""
    graph = Graph()
    from_input, input_offsets, from_memory, memory_offsets = parts(network)
    scales = {name: HEADROOM * largest / FULL for name, largest in ranges.items()}
    layer = lambda x: x.detach().numpy()
    hidden, share = network.memory.hidden_size, 1 / 32768

    features = graph.signal("features", len(network.mean), scales["features"])
    memory = graph.signal("memory", hidden, share)
    enter = network.enter
    entered = graph.matrix(
        features, layer(enter.weight), layer(enter.bias), scales["entered"], relu=True
    )
    found = []
    for i, gate in enumerate(("reset", "keep", "new")):
        a = graph.matrix(
            entered, from_input[i], input_offsets[i], scales[f"{gate}_input"]
        )
        scale = scales[f"{gate}_memory"]
        b = graph.matrix(memory, from_memory[i], memory_offsets[i], scale)
        if gate == "new":
            b = graph.add("MUL", (found[0], b), hidden, scale, tfl.MulOptionsT(), 2)
        scale = scales[f"{gate}_sum"]
        total = graph.add("ADD", (a, b), hidden, scale, any_scale(tfl.AddOptionsT()), 3)
        curve = "TANH" if gate == "new" else "LOGISTIC"
        found.append(graph.add(curve, (total,), hidden, share, version=3))
    _, keep, new = found
    difference = any_scale(tfl.SubOptionsT())
    change = graph.add("SUB", (memory, new), hidden, 2 * share, difference, 5)
    kept = graph.add("MUL", (keep, change), hidden, 2 * share, tfl.MulOptionsT(), 2)
    after = graph.add(
        "ADD", (new, kept), hidden, share, any_scale(tfl.AddOptionsT()), 3
    )
    leave = network.leave
    left = graph.matrix(after, layer(leave.weight), layer(leave.bias), scales["left"])
    gains = graph.add("LOGISTIC", (left,), graph.size(left), share, version=3)
    signals = {
        "features": features,
        "memory": memory,
        "gains": gains,
        "new_memory": after,
    }
    units = {
        name: {"size": graph.size(x), "unit": graph.scale(x)}
        for name, x in signals.items()
    }
    return graph.write([features, memory], [gains, after]), units


class Step:
    """Runs the file on this computer, with TensorFlow's plain reference arithmetic, which
    is what Arm says its units reproduce."""

    def __init__(self, model):
        self.interpreter = Interpreter(
            model_content=model,
            experimental_op_resolver_type=OpResolverType.BUILTIN_REF,
        )
        self.interpreter.allocate_tensors()
        self.inputs = self.interpreter.get_input_details()
        self.outputs = self.interpreter.get_output_details()

    def gains(self, features):
        """For (hop, feature), starting with an empty memory: shares from 0 to 1."""
        scale = self.inputs[0]["quantization"][0]
        features = np.clip(np.round(features / scale), -FULL, FULL).astype(np.int16)
        memory = np.zeros(self.inputs[1]["shape"], np.int16)
        gains = []
        for hop in features:
            self.interpreter.set_tensor(self.inputs[0]["index"], hop[None])
            self.interpreter.set_tensor(self.inputs[1]["index"], memory)
            self.interpreter.invoke()
            gains.append(self.interpreter.get_tensor(self.outputs[0]["index"])[0])
            memory = self.interpreter.get_tensor(self.outputs[1]["index"])
        return np.array(gains) * self.outputs[0]["quantization"][0]


def microphones(manifest, cache):
    """What the microphones deliver in each scene, by the scene's name. Like `crosim`, but
    their own noise is drawn differently."""
    for line in manifest.read_text().splitlines():
        name, scene = hashlib.sha256(line.encode()).hexdigest(), json.loads(line)
        target, noise = (
            np.stack(
                [
                    wavfile.read(cache / name / f"{part}_mic_{mic}.wav")[1]
                    for mic in MICS
                ]
            )
            for part in ("target", "noise")
        )
        rng = np.random.default_rng(scene["seed"])
        heard = target + noise * 10 ** (-scene["snr_db"] / 20)
        heard += SELF_NOISE_PA * rng.standard_normal(heard.shape)
        mics = torch.from_numpy((heard / FULL_SCALE_PA).clip(-1, 1).astype(np.float32))
        yield name, mics[None, :, : mics.shape[-1] // HOP * HOP]


@torch.no_grad()
def play(network, mics, gains):
    """The sound with these gains, from 0 to 1, in place of the network's own."""
    db = network.gains_db(mics)
    if gains is not None:
        db = LEAST_DB + (MOST_DB - LEAST_DB) * torch.from_numpy(gains).to(db).view_as(
            db
        )
    return network.play(mics, network.filters_from(db))[0].numpy(), db


def difference(network, model, manifest, cache):
    """How far the sound and the gains are from the original's, over all scenes."""
    run, below, off = Step(model), [], []
    for _, mics in microphones(manifest, cache):
        with torch.no_grad():
            features = network.scaled(mics)[0].numpy()
        ours, our_db = play(network, mics, run.gains(features))
        original, db = play(network, mics, None)
        error = np.sqrt(np.mean((ours - original) ** 2) / np.mean(original**2))
        below.append(20 * np.log10(error))
        off.append((our_db - db).abs().flatten().numpy())
    off = np.concatenate(off)
    return {
        "scenes": len(below),
        "sound_error_db": {
            "median": float(np.median(below)),
            "worst": float(max(below)),
        },
        "gain_error_db": {
            "median": float(np.median(off)),
            "99th percentile": float(np.percentile(off, 99)),
        },
    }


def vela(unit, memory, model, folder, *more):
    """Fails if anything would be left to the processor."""
    accelerator, system = UNITS[unit]
    command = [Path(sys.executable).with_name("vela"), model]
    command += ["--accelerator-config", accelerator, "--output-dir", folder]
    command += ["--config", CONFIG, "--system-config", system, "--memory-mode", memory]
    run = subprocess.run([*command, *more], capture_output=True, text=True, check=False)
    if run.returncode or "CPU operators = 0" not in run.stdout.replace("  ", " "):
        raise SystemExit(run.stdout + run.stderr)


def compile_for(unit, memory, model, out):
    """Vela's estimate of the milliseconds for one step, and the KiB it takes."""
    folder = out / unit / memory.lower()
    vela(unit, memory, model, folder)
    summary = next(folder.glob("*_summary_*.csv"))
    with summary.open() as file:
        found = next(csv.DictReader(file))
    flash = ("on_chip_flash", "off_chip_flash")
    return {
        "ms": 1000 * float(found["inference_time"]),
        "signals_kib": float(found["sram_memory_used"]),
        "weights_kib": sum(float(found[f"{kind}_memory_used"]) for kind in flash),
    }


def example(model, features):
    """One step in the middle of a scene, as the bytes that go in and have to come out:
    features, memory, gains and new memory."""
    run = Step(model)
    run.gains(features[: len(features) // 2])
    memory = run.interpreter.get_tensor(run.outputs[1]["index"])
    scale = run.inputs[0]["quantization"][0]
    hop = np.clip(np.round(features[len(features) // 2] / scale), -FULL, FULL)
    going_in = [hop.astype(np.int16)[None], memory]
    for x, values in zip(run.inputs, going_in, strict=True):
        run.interpreter.set_tensor(x["index"], values)
    run.interpreter.invoke()
    coming_out = [run.interpreter.get_tensor(x["index"]) for x in run.outputs]
    return b"".join(x.astype("<i2").tobytes() for x in going_in + coming_out)


def write_for_kit(model, units, check, folder):
    """The commands and weights for the neural unit, without TensorFlow around them, and
    where in its working memory everything goes."""
    vela("u55", "Weights_In_Mram", model, folder, "--output-format", "raw")
    with np.load(folder / f"{model.stem}_vela.npz") as found:
        # With `tobytes`, because numpy leaves zeros at the end out of a string.
        commands, weights = (found[f"{x}_data"].tobytes() for x in ("cmd", "weight"))
        regions = [int(found["weight_region"]), int(found["scratch_region"])]
        regions += [
            int(x) for way in ("input", "output") for x in found[f"{way}_region"]
        ]
        places = [int(x) for way in ("input", "output") for x in found[f"{way}_offset"]]
        sizes = [
            2 * int(shape[-1])
            for way in ("input", "output")
            for shape in found[f"{way}_shape"]
        ]
        arena = int(found["scratch_size"])
    if regions != [0, 1, 1, 1, 1, 1] or sizes != [
        2 * x["size"] for x in units.values()
    ]:
        raise SystemExit(
            "Vela arranged the step differently from what firmware/ expects"
        )
    lines = ["/* Written by python/npu.py. */", "#pragma once"]
    lines.append(f"#define STEP_ARENA_BYTES {arena}")
    lines.append(f"#define STEP_FEATURE_STEP {units['features']['unit']!r}f")
    for name, place, size in zip(units, places, sizes, strict=True):
        lines.append(f"#define STEP_{name.upper()}_AT {place}")
        lines.append(f"#define STEP_{name.upper()}_BYTES {size}")
    (folder / "step.h").write_text("\n".join(lines) + "\n")
    (folder / "commands.bin").write_bytes(commands)
    (folder / "weights.bin").write_bytes(weights)
    (folder / "check.bin").write_bytes(check)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weights", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--ranges", type=Path, required=True, help="training scenes")
    parser.add_argument("--scenes", type=Path, help="to compare the sound in")
    parser.add_argument("--cache", type=Path, default=Path("../cache/scenes"))
    args = parser.parse_args()

    network = FiveNetwork().read(args.weights.read_bytes())
    ranges = {}
    for _, mics in microphones(args.ranges, args.cache):
        with torch.no_grad():
            features = network.scaled(mics)[0]
        for name, x in signals(network, features).items():
            ranges[name] = max(ranges.get(name, 0.0), float(x.abs().max()))

    args.out.mkdir(parents=True, exist_ok=True)
    model, units = step(network, ranges)
    file = args.out / "b8_step.tflite"
    file.write_bytes(model)
    report = {"signals": units, "largest": ranges, "estimates": {}}
    for unit in UNITS:
        for memory in ("Weights_In_Sram", "Weights_In_Mram"):
            found = compile_for(unit, memory, file, args.out)
            report["estimates"][f"{unit} {memory.lower()}"] = found
            print(
                f"{unit}, {memory.lower().replace('_', ' ')}: {found['ms']:.2f} ms per step"
            )
    write_for_kit(file, units, example(model, features.numpy()), args.out / "u55/kit")
    if args.scenes:
        found = difference(network, model, args.scenes, args.cache)
        report["difference"] = found
        print(
            f"{found['scenes']} scenes: the sound differs by {found['sound_error_db']} dB, "
            f"the gains by {found['gain_error_db']} dB"
        )
    (args.out / "b8_step.json").write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
