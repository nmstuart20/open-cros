# Data sources and licenses

| Data | Used for | License | In this repository? |
| --- | --- | --- | --- |
| MIT KEMAR, normal pinna | Head responses | Free to use, authors must be cited | Yes, `assets/mit_kemar_normal_pinna.sofa` |
| LibriSpeech `dev-clean` | Development speech and babble | CC BY 4.0 | No, download it (see the README) |

Both allow commercial use with credit.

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

## LibriSpeech

- Copyright 2014 by Vassil Panayotov, CC BY 4.0
- Cite: V. Panayotov, G. Chen, D. Povey and S. Khudanpur, "LibriSpeech: an ASR corpus
  based on public domain audio books", ICASSP 2015.
- Home: https://www.openslr.org/12/
- `dev-clean.tar.gz`, MD5 `42e2234ba48799c1f50f24a7926300a1`
- Changes made: `python/import_librispeech.py` converts utterances to 16-bit WAV and
  mixes talkers into babble. It always gives the same files, and every scene manifest
  holds the SHA-256 of each recording it uses.
