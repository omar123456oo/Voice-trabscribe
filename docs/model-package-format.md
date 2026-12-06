# Offline Model Package Format

Models are never downloaded by the installed application. They are installed from a local folder
(USB drive, network share, or a folder built with `scripts/fetch-models.mjs`) through **Models → Install model**.

## Folder layout

```
<package>/
  manifest.json
  <model files listed in the manifest>
```

## manifest.json

```json
{
  "kind": "asr | vad | denoise | diarization | llm",
  "name": "whisper-small",
  "version": "1.0.0",
  "licence": "MIT",
  "files": [
    { "name": "model.bin", "sha256": "<hex>", "sizeBytes": 123456 }
  ]
}
```

- `kind`, `name`, `version`: letters, digits, `.`, `_`, `-`; 1–64 characters. `..` is rejected.
- `files[].name` (or `files[].path`): relative path inside the package.
- Optional top-level `sha256` and `sizeBytes`. When missing, `sha256` is the SHA-256 of the sorted
  `"path:sha256"` list joined with newlines, and `sizeBytes` is the sum of file sizes.
- English-only Whisper names (ending `.en`) are rejected.

## Install rules

1. Every file is hashed and size-checked **before** anything is copied.
2. Files are copied to a temporary folder in `<data-dir>/models/<kind>/`, then renamed atomically.
3. A database row in `model_registry` is written only after the copy succeeded.
4. A package that fails any check leaves nothing behind.

## Kinds and what uses them

| Kind | Example name | Used by | Licence |
|---|---|---|---|
| asr | whisper-small, whisper-large-v3-turbo | Transcription (faster-whisper) | MIT |
| vad | silero | Speaker detection | MIT |
| denoise | deepfilternet3 | Noise reduction | MIT / Apache-2.0 |
| diarization | pyannote-segmentation, 3dspeaker-embedding | Speaker detection | MIT, Apache-2.0 |
| llm | qwen3-1.7b (one `.gguf` file) | Topic titles and summaries | Apache-2.0 |

## Building packages (on a machine with internet)

```bash
node scripts/fetch-models.mjs --model small        # Whisper small
node scripts/fetch-models.mjs --kind vad
node scripts/fetch-models.mjs --kind denoise
node scripts/fetch-models.mjs --kind diarization
node scripts/fetch-models.mjs --kind llm           # Qwen3-1.7B Q8_0 GGUF, 1.83 GB
```

Packages are written to `vendor/models/<kind>/<name>-<version>/`. Copy those folders to the offline machine.
