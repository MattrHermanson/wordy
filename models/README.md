# Models

The Whisper and pyannote models are not committed to git. The app loads them
offline from this directory (`config.MODEL_DIR` and `config.DIARIZATION_DIR`),
so download them here before running or packaging the app.

Expected layout:

```
models/
├── whisper-base/
└── pyannote-speaker-diarization-community-1/
```

## Download

Both models come from Hugging Face. `pyannote/speaker-diarization-community-1`
is gated: accept its terms on https://huggingface.co/pyannote/speaker-diarization-community-1
and authenticate first with `uv run hf auth login` (or set `HF_TOKEN`).

```sh
uv run python - <<'PY'
from huggingface_hub import snapshot_download

snapshot_download("openai/whisper-base", local_dir="models/whisper-base")
snapshot_download(
    "pyannote/speaker-diarization-community-1",
    local_dir="models/pyannote-speaker-diarization-community-1",
)
PY
```

The larger files (`models/whisper-base/model.safetensors`, ~277 MB, and the
pyannote `.bin` weights) are required for the app to start.

## CI / packaging

`Wordy.spec` bundles everything under `models/`, so a fresh checkout or CI
build has no models until this download step runs (with an `HF_TOKEN` secret
or an equivalent cached models archive). Run it before
`uv run pyinstaller --clean --noconfirm Wordy.spec`.
