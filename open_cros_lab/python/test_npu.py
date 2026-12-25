import numpy as np
import pytest
import torch

from network import HOP, FiveNetwork
from npu import Step, compile_for, signals, step


@pytest.fixture(scope="module")
def network():
    """Untrained and small, with sums large enough to bend the curves."""
    torch.manual_seed(0)
    net = FiveNetwork(24)
    with torch.no_grad():
        for matrix in (net.memory.weight_ih_l0, net.memory.weight_hh_l0):
            matrix *= 4
        net.leave.weight *= 10
    net.round_to_file()
    return net


@pytest.fixture(scope="module")
def features(network):
    rng = np.random.default_rng(1)
    size = len(network.mean)
    return torch.from_numpy(rng.normal(size=(300, size)).astype(np.float32))


@pytest.fixture(scope="module")
def model(network, features):
    ranges = {k: float(x.abs().max()) for k, x in signals(network, features).items()}
    return step(network, ranges)


def test_whole_numbers_give_the_same_gains(network, features, model):
    with torch.no_grad():
        entered = torch.relu(network.enter(features))
        left = network.leave(network.memory(entered[None])[0][0])
        expected = torch.sigmoid(left).numpy()
    gains = Step(model[0]).gains(features.numpy())
    assert expected.std() > 0.1
    # 300 steps, so that errors in the memory would have added up.
    assert np.abs(gains - expected).max() < 2e-3


def test_too_loud_sound_is_cut_off_and_does_not_wrap_around(features, model):
    run = Step(model[0])
    limit = 32767 * model[1]["features"]["unit"]
    loud = 100 * features.numpy()
    assert np.abs(loud).max() > 2 * limit
    assert np.array_equal(run.gains(loud), run.gains(loud.clip(-limit, limit)))


@pytest.mark.parametrize("unit", ["u85", "u55"])
def test_the_neural_unit_takes_everything(tmp_path, model, unit):
    file = tmp_path / "step.tflite"
    file.write_bytes(model[0])
    found = compile_for(unit, "Weights_In_Mram", file, tmp_path)
    # A step comes every 4 ms.
    assert 0 < found["ms"] < 1000 * HOP / 16_000
    assert list((tmp_path / unit).rglob("*_vela.tflite"))


def test_a_weights_file_can_be_read_back(network):
    data = network.to_bytes()
    assert FiveNetwork(24).read(data).to_bytes() == data
    with pytest.raises(ValueError):
        FiveNetwork(24).read(data + b"0000")
