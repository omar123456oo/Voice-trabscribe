# Development Status

**Current phase:** Phase 2 — Audio management: **complete on Linux, merged to `main`** (Windows verification pending a Windows machine).
**Next phase:** Phase 3 — Transcription (faster-whisper, Arabic / English / mixed).
**Last updated:** 2026-12-04

## Completed features

### Phase 2 — Audio management

| Area | What works |
|---|---|
| Audio tools | LGPL FFmpeg n8.1 build fetched by `npm run ffmpeg:fetch` with SHA-256 verification; located through `OVI_FFMPEG_DIR`, the repository `vendor/` folder or `PATH`; shown on the dashboard |
| Validation | Each file is probed before import: format, codec, duration, sample rate, channels, size. Empty files, files without audio and damaged files (ffprobe failure, decode error in the first 30 s, or under 100 ms) are refused with a clear message |
| Import | Native file dialog (up to 50 files), preview with metadata and per-file errors, import as background jobs. The original is copied via a temporary file, fsynced, renamed, made read-only and hashed (SHA-256). Disk space is checked first. Formats tested: WAV, MP3, M4A (AAC), FLAC |
| Waveform | Peaks (50 per second) computed with FFmpeg and stored next to the audio |
| Live recording | Microphone selection, level meter, timer, pause / resume (paused audio is not recorded), stop and save, discard with confirmation. Audio is written to disk chunk by chunk (fsync) at the device rate, 16-bit mono WAV. On stop, the same check used for imports (ffprobe + a 30 s decode check) runs on the finished file before it is marked "Ready"; a recording that fails the check is kept (the audio is never deleted) and marked "Failed" with the reason, instead of being silently accepted |
| Crash recovery | A recording interrupted by a crash or power loss is repaired at the next start, checked the same way as a normal stop, and listed as "Recovered" if it passes or "Failed" if it does not. Jobs interrupted by a crash are marked failed and their partial files removed |
| Playback | Player with waveform, click-to-seek, slider, speed 0.5×–2×, Space and arrow-key control. Streams over `ovi-media://` with byte ranges |
| Background jobs | Persistent queue, one worker, live progress in the UI, cancel, error text. Processing screen lists all jobs |
| Projects | List with search (Arabic and English), Active / Archived / All filter, rename, archive, delete with a confirmation that names the project (removes rows and files). Project page with recordings table, player and processing history |
| Backup | Export a project to `.oviproj`; restore it as a new project with new IDs. Unsafe or newer archives are refused; damaged audio is detected by hash |
| Security | Renderer never handles file paths (single-use tokens); media protocol serves only files inside the projects folder; archive entries checked for path tricks and symlinks |
| Languages | All new screens in English and Arabic, right-to-left layout; the waveform and time always run left to right |

### Phase 1 — Foundation

| Area | What works |
|---|---|
| Repository | npm workspaces monorepo, `uv`-managed Python engine, environment check (`node scripts/check-env.mjs`) |
| Desktop shell | Electron 45, `app://` protocol with strict CSP, network blocking, navigation / window-open / webview / permission guards, single-instance lock, logs in `<dataDir>/logs` |
| Secure IPC | Sandboxed preload with `window.ovi.invoke/on/platform` only; channel allowlist; sender check; zod validation of every request and engine response |
| AI engine | Python 3.12 JSON-RPC 2.0 over stdio with stdout protection; hardware detection |
| Engine supervision | Ready detection, automatic restart (3 in 60 s), startup timeout, graceful shutdown, Retry in the UI |
| Database | SQLite, 13 entities, Alembic migrations `0001`, `0002` run at every start |
| User interface | Angular 20 shell, navigation, engine status, Arabic / English with right-to-left layout, dashboard with real figures |

## In-progress features

- None.

## Pending features

- Phase 3: transcription (faster-whisper), model manager, live transcription (the toggle is shown disabled).
- Phases 4–7: see `docs/superpowers/plans/2026-12-04-roadmap.md`.

## Known limitations

- Tested on Linux only. Windows is the production target; Windows tests need a Windows machine.
- The FFmpeg build is the rolling `latest` n8.1 build, verified by checksum. The exact build is pinned at packaging (Phase 7). The LGPL source offer and notices are also Phase 7 tasks (see `docs/third-party-licences.md`).
- Damage later than the first 30 seconds of a file is not detected at import; it is found when the file is transcribed.
- Live recordings use the device's sample rate (usually 48 kHz), about 5.5 MB per minute.
- If a project folder cannot be deleted (for example a file locked by another program on Windows), the project rows are still deleted and the folder is left; it is logged.
- Interrupted jobs are not resumed automatically; the user imports again.
- One job runs at a time.
- The `@angular/build:unit-test` builder used for renderer tests is marked experimental by Angular.
- No owner-supplied recordings exist. Tests use generated tones and Chromium's fake microphone.
- Pilot / GCI classification rules: the owner has no real document yet. Phase 4 will use a placeholder test-demo vocabulary/call-sign set (clearly marked as a demo, not real rules) so the classification feature can be built and tested; it is swapped for the real rules when the owner provides them.
- The NVIDIA GPU on the development machine uses the nouveau driver, so CUDA is unavailable; the app runs in CPU mode.
- Installer packaging is Phase 7. The app runs from source with `npm run dev`.
- Minimum hardware confirmed by the owner: 4-core CPU, 8 GB RAM, no GPU. All performance decisions target this floor.
- No Windows machine available yet for Windows verification; Linux is the only platform tested so far.

## Test results (2026-12-04, Linux, Zorin OS 18.1, FFmpeg n8.1.4-3-gdda796fddf-20261204)

| Suite | Command | Result |
|---|---|---|
| Shared contracts | `npm run test:contracts` | 19 passed |
| AI engine (pytest) | `npm run test:engine` | 115 passed |
| Electron main (vitest) | `npm run test:main -w apps/desktop` | 55 passed |
| Renderer (Angular + vitest) | `npm run test:renderer -w apps/desktop` | 34 passed |
| End-to-end, online | `npm run e2e` | 19 passed (4 consecutive full runs, no failures) |
| End-to-end, **offline** (network namespace with loopback only) | `node scripts/e2e-offline.mjs` | 19 passed (2 runs) |
| Lint / type-check | `uv run ruff check .`, `npm run typecheck -w apps/desktop`, `ng build` (strict templates) | clean |

End-to-end coverage added in Phase 2: import of WAV / MP3 / M4A / FLAC with exact durations and byte-identical read-only originals; refusal of a fake file; live recording 3 s + pause + 2 s = 5 s; recovery and playback after the app is killed during recording; cancel of a queued import; rename, search, archive, delete; export and restore; playback over `ovi-media://`; refusal of media URLs that are not recordings.

## Next development actions

1. Owner review of Phase 2 (`npm run dev`: create a project, import audio, record, play, export).
2. `phase-1-foundation` and `phase-2-audio` are merged into `main`. Still open: a Windows machine for Windows verification; the real Pilot / GCI rules (a test-demo placeholder will stand in for Phase 4 until then).
3. Write the detailed Phase 3 plan (transcription).
