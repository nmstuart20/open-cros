from types import SimpleNamespace

import torch

from speech_features import LAYER, SpeechFeatures


def model(x, output_hidden_states):
    """Stands in for WavLM, which is too large to download for a test."""
    frames = x.unfold(-1, 400, 320)
    return SimpleNamespace(hidden_states=[None] * LAYER + [frames])


def test_clean_speech_scores_best_at_any_level_and_noise_can_be_learned_from():
    torch.manual_seed(0)
    speech, noise = torch.randn(2, 3, 16_000)
    measure = SpeechFeatures(model)
    clean = measure.reference(speech)
    assert torch.allclose(measure.score(clean, speech * 0.01), torch.ones(3))

    noise.requires_grad_()
    score = measure.score(clean, speech + noise)
    assert (score < 0.9).all()
    score.sum().backward()
    assert noise.grad.abs().max() > 0
