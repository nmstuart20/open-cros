"""How alike two sounds are to a speech model: the measure that B7 learns from (SPEC §9.6).

WavLM (Microsoft, CC BY-SA 3.0) learned from unlabelled speech what tells one moment of it
from another. Its middle layers follow which words can be understood better than STOI or
HASPI do. It is not one of the recognizers that judge programs (`recognize.py`).

Needs `transformers`, and downloads the model (380 MB) once:

    uv run --with transformers==5.27.1 train.py ... --speech-weight 5
"""

import torch
from torch.nn import functional

MODEL = "microsoft/wavlm-base-plus"
REVISION = "4c66d4806a428f2e922ccfa1a962776e232d487b"
LAYER = 8


def load(device):
    """The model up to `LAYER`, with fixed weights."""
    from transformers import WavLMModel

    model = WavLMModel.from_pretrained(MODEL, revision=REVISION)
    model.encoder.layers = model.encoder.layers[:LAYER]
    return model.eval().requires_grad_(False).to(device)


class SpeechFeatures:
    def __init__(self, model):
        self.model = model

    @torch.no_grad()
    def reference(self, ref):
        return self.features(ref)

    def score(self, clean, ear):
        """For each scene, from -1 to 1. `clean` is from `reference`."""
        return functional.cosine_similarity(clean, self.features(ear), dim=-1).mean(-1)

    def features(self, x):
        """(scene, time, feature). Level doesn't matter, only what is heard."""
        x = (x - x.mean(-1, keepdim=True)) / (x.std(-1, keepdim=True) + 1e-9)
        return self.model(x, output_hidden_states=True).hidden_states[LAYER]
