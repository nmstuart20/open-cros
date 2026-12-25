# Data sources and licenses

| Data | Used for | License | In this repository? |
| --- | --- | --- | --- |
| MIT KEMAR, normal pinna | Head responses | Free to use, authors must be cited | Yes, `assets/mit_kemar_normal_pinna.sofa` |
| LibriSpeech `dev-clean` | Development speech and babble | CC BY 4.0 | No, download it (see the README) |
| LibriSpeech `train-clean-100` | Training networks, never scoring | CC BY 4.0 | No, download it (see the README) |
| WavLM base plus, a speech model | Training B7 and B8, never scoring | **CC BY-SA 3.0** | No, `train.py` downloads it |
| EasyCom `Device_ATFs_v2.h5` | Microphone responses on glasses | **CC BY-NC 4.0, non-commercial only** | No, download it (see the README) |

KEMAR and LibriSpeech allow commercial use with credit. **EasyCom doesn't.** Before anything
commercial, replace it with measurements of your own glasses (SPEC §5.1, `glasses_measured`) and
get advice on whether programs tuned with it are affected. The clearest case is a network
trained with it: `candidates/b6_network.weights`, `b7_network.weights` and
`b8_network.weights` stay out of git, and have to be trained again on your own measurements.

## MIT KEMAR

- Copyright 1994 by the MIT Media Laboratory. "Provided free with no restrictions on
  use, provided the authors are cited when the data is used in any research or
  commercial application."
- Cite: B. Gardner and K. Martin, "HRTF Measurements of a KEMAR Dummy-Head
  Microphone", MIT Media Lab Perceptual Computing Technical Report 280, 1994.
- Home: https://sound.media.mit.edu/resources/KEMAR/
- File: https://sofacoustics.org/data/database/mit/mit_kemar_normal_pinna.sofa
  (identical to the copy in Pyroomacoustics 0.11.1)
- SHA-256: `e7035994f5fd754058424c061380ee92b1d5ed58fccef2887a4266916616acdf`

## EasyCom

- Copyright Meta Platforms, CC BY-NC 4.0. Don't put the file, or `data/glasses.sofa` made
  from it, in this repository.
- Cite: J. Donley et al., "EasyCom: An Augmented Reality Dataset to Support Algorithms for
  Easy Communication in Noisy Environments", arXiv:2107.04174, 2021.
- Home: https://github.com/facebookresearch/EasyComDataset
- File: `Calibration/Array Transfer Functions/Device_ATFs_v2.h5`, 66 MB
- SHA-256: `84c5de7ac54e5351e0dcd6afc2637622f7da090e73097b916f8d19a7565757fd`
- Changes made: `python/import_easycom.py` keeps the left temple, right temple and front
  center microphones, mirrors the first two for the other side, and shifts all in time to match KEMAR. It always gives the same file.

## WavLM base plus

- By Microsoft, CC BY-SA 3.0 according to its model card
- Cite: S. Chen et al., "WavLM: Large-Scale Self-Supervised Pre-Training for Full Stack Speech
  Processing", arXiv:2110.13900, 2021.
- Home: https://huggingface.co/microsoft/wavlm-base-plus, revision
  `4c66d4806a428f2e922ccfa1a962776e232d487b`
- `pytorch_model.bin`, SHA-256 `3bb273a6ace99408b50cfc81afdbb7ef2de02da2eab0234e18db608ce692fe51`
- Used unchanged, to compare sounds while B7 and B8 train. They hold none of its weights. Get advice
  before anything commercial on whether "share alike" reaches a network trained this way.

## LibriSpeech

- Copyright 2014 by Vassil Panayotov, CC BY 4.0
- Cite: V. Panayotov, G. Chen, D. Povey and S. Khudanpur, "LibriSpeech: an ASR corpus
  based on public domain audio books", ICASSP 2015.
- Home: https://www.openslr.org/12/
- `dev-clean.tar.gz`, MD5 `42e2234ba48799c1f50f24a7926300a1`
- `train-clean-100.tar.gz`, MD5 `2a93770f6d5c6c964bc36631d331a522`. It shares no talker with
  `dev-clean`.
- Changes made: `python/import_librispeech.py` converts utterances to 16-bit WAV and
  mixes talkers into babble. It also measures the pitch of each voice. It always gives the
  same files, and every scene manifest holds the SHA-256 of each recording it uses.
