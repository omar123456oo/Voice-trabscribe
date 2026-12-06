# Installation

## Requirements

- Windows 10/11 64-bit or Linux x86_64 (Ubuntu 22.04+ or equivalent).
- 4 CPU cores and 8 GB RAM minimum. 16 GB RAM recommended for Whisper large-v3 or Qwen3 summaries on long recordings.
- About 1 GB for the application, plus model sizes (Whisper small ≈ 0.5 GB, large-v3 ≈ 3 GB, Qwen3-1.7B ≈ 1.8 GB).
- No internet connection is needed after installation.

## Install

- **Windows:** run `Offline Voice Intelligence Setup <version>.exe` and follow the steps.
- **Linux:** run the `.AppImage` (make it executable first), or install the `.deb` with `sudo apt install ./<file>.deb`.

The installer contains the application, its own Python runtime, the AI engine, and FFmpeg (LGPL build).
AI models are installed separately (next section).

## Install models

1. Copy the model package folders (see `docs/model-package-format.md`) to the computer.
2. Open **Transcription → Install model** and choose a package folder. Repeat for each package.
3. Minimum for transcription: one Whisper model. Speaker detection: `silero`, `pyannote-segmentation`,
   `3dspeaker-embedding`. Noise reduction: `deepfilternet3`. Topics and summaries: `qwen3-1.7b`.

## Data location

All projects, recordings and the database are stored in the application data folder
(`%APPDATA%\Offline Voice Intelligence` on Windows, `~/.config/Offline Voice Intelligence` on Linux).
Set `OVI_DATA_DIR` to use another folder. Original audio files are never modified.

## Uninstall

Uninstall from the operating system. The data folder is kept; delete it manually to remove all projects.

## Building the installer (developers)

Build on the target operating system:

```bash
npm ci
node scripts/fetch-ffmpeg.mjs
node scripts/bundle-engine.mjs      # Python runtime + engine + FFmpeg into apps/desktop/build/
npm run build -w packages/shared-contracts
npm run dist -w apps/desktop        # installers in apps/desktop/release/
```
