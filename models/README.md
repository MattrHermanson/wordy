# Models

The Whisper and pyannote models are not committed to git. The app loads them
offline from this directory (`config.whisper_model_path()` and
`config.DIARIZATION_DIR`), so download them here before running or packaging
the app.

Expected layout:

```
models/
├── whisper-base/
│   └── ggml-base.bin
└── pyannote-speaker-diarization-community-1/
```

## Download

### Whisper (`ggml-base.bin`)

Wordy transcribes with [whisper.cpp](https://github.com/ggerganov/whisper.cpp)
via the `pywhispercpp` binding. The model is the fp16 Whisper base ggml file
(148 MB) from the whisper.cpp Hugging Face repo:

```sh
curl -L -o models/whisper-base/ggml-base.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin
```

Verify the download:

```sh
shasum -a 256 models/whisper-base/ggml-base.bin
# 60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe
```

### Pyannote diarization

`pyannote/speaker-diarization-community-1` is gated: accept its terms on
https://huggingface.co/pyannote/speaker-diarization-community-1 and
authenticate first with `uv run hf auth login` (or set `HF_TOKEN`).

```sh
uv run python - <<'PY'
from huggingface_hub import snapshot_download

snapshot_download(
    "pyannote/speaker-diarization-community-1",
    local_dir="models/pyannote-speaker-diarization-community-1",
)
PY
```

The pyannote `.bin` weights are required for the app to start.

## Model attribution

The Whisper model file is derived from OpenAI's Whisper `base` model:
`ggml-base.bin` from https://huggingface.co/ggerganov/whisper.cpp (fp16,
147,951,465 bytes, SHA-256
`60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe`).
It is distributed under the MIT license of the whisper.cpp repository
(https://github.com/ggerganov/whisper.cpp/blob/master/LICENSE); Whisper
itself is released by OpenAI under the MIT license.

## CI / packaging

`Wordy.spec` bundles everything under `models/`, so a fresh checkout or CI
build has no models until this download step runs (with an `HF_TOKEN` secret
for pyannote or an equivalent cached models archive). Run it before
`uv run pyinstaller --clean --noconfirm Wordy.spec`.
