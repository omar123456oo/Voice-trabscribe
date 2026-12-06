# Third-party Licences

The application is distributed commercially. Every dependency must allow commercial redistribution. Update this table when you add a dependency.

## Runtime dependencies

| Component | Used for | Licence |
|---|---|---|
| Electron | Desktop shell | MIT |
| Angular, Angular Material, Angular CDK | User interface | MIT |
| RxJS | Async state | Apache-2.0 |
| zod | IPC validation | MIT |
| electron-log | Logging | MIT |
| Python (CPython) | Engine runtime | PSF-2.0 |
| SQLAlchemy | Database access | MIT |
| Alembic | Migrations | MIT |
| psutil | Hardware information | BSD-3-Clause |
| IBM Plex Sans, IBM Plex Sans Arabic (@fontsource) | UI text | OFL-1.1 |
| Material Symbols (material-symbols) | UI icons | Apache-2.0 |
| FFmpeg / ffprobe (BtbN `lgpl` build, n8.1) | Audio decoding, probing, peaks | **LGPL-2.1-or-later** (see below) |
| fpdf2 | PDF report layout | **LGPL-3.0-only** (see below) |
| python-bidi | Right-to-left reordering for Arabic in PDF reports | **LGPL-3.0** (see below) |
| arabic-reshaper | Arabic glyph joining for PDF reports | MIT |
| llama-cpp-python (llama.cpp) | Local LLM runtime for topic titles and summaries | MIT |
| Qwen3-1.7B GGUF (model package, not bundled in the installer by default) | Topic titles and summaries | Apache-2.0 |
| Noto Sans, Noto Naskh Arabic (vendored in `services/ai-engine/app/reports/fonts/`) | PDF report text | OFL-1.1 |

### fpdf2 and python-bidi (LGPL)

Both are used as unmodified Python packages imported at runtime, installed as separate files in the engine's environment, so a user can replace them. Distribution obligations: ship the LGPL-3.0 licence text and a notice naming both packages, keep them as separately replaceable installed packages (not merged into a single binary that prevents swapping), and offer the source of the exact versions shipped.

### FFmpeg (LGPL)

The application runs FFmpeg as separate executables (`ffmpeg`, `ffprobe`); it does not link to FFmpeg libraries. The build used is the BtbN FFmpeg-Builds `lgpl` variant, configured without `--enable-gpl` and without `--enable-nonfree` (checked with `ffmpeg -buildconf`). `scripts/fetch-ffmpeg.mjs` downloads it, verifies the SHA-256 from the release's `checksums.sha256`, and stores `LICENSE.txt` and `SOURCE.txt` (URL, hash, date) next to the binaries in `vendor/ffmpeg/<platform>-x64/`.

Obligations for distribution (Phase 7 packaging checklist):
- Ship the LGPL licence text and a notice that FFmpeg is used under the LGPL.
- Offer the corresponding FFmpeg source (the exact upstream tag and build scripts) or a written offer, for at least three years.
- Do not prevent users from replacing the FFmpeg executables.
- Pin the exact build (not the rolling `latest`) and record its hash.

## Development-only dependencies (not shipped)

| Component | Licence |
|---|---|
| TypeScript, esbuild, vitest, Playwright | Apache-2.0 / MIT |
| pytest, ruff | MIT |

## Planned (verify before adding)

See roadmap §4: faster-whisper (MIT), Silero VAD (MIT), DeepFilterNet (MIT/Apache-2.0), sherpa-onnx (Apache-2.0), llama.cpp (MIT), Qwen3 models (Apache-2.0), ReportLab (BSD).
