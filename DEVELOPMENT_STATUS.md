# Development Status

**Current phase:** Phases 4–7 code complete on branches `phase-4-speakers` → `phase-5-topics` → `phase-7-production` (stacked, not merged). Untested since Phase 4 Task 5 by owner request; installers not yet built.
**Next steps:** run the test suites, build installers on Linux and Windows, run docs/offline-verification.md, then merge the stacked branches into `main`.
**Last updated:** 2026-12-05

## Completed features

### Phase 7 — Production (branch `phase-7-production`, 2026-12-06, partial)

- Installer config: `apps/desktop/electron-builder.yml` (Linux AppImage + deb, Windows NSIS), `npm run dist -w apps/desktop`.
- `scripts/bundle-engine.mjs`: relocatable CPython 3.12 (python-build-standalone, SHA-256 verified) + locked engine
  dependencies + engine source + FFmpeg + licence notices into `apps/desktop/build/`, with a smoke import.
- Documents: INSTALLATION.md, USER_GUIDE.md, docs/model-package-format.md, docs/offline-verification.md,
  Phase 7 notes in SECURITY.md, documents index in README.md.
- **Not done:** installers not yet built or run; Windows build needs a Windows machine (roadmap §6 item 2);
  no code signing; offline verification checklist, performance benchmarks and recovery tests not executed
  (owner asked to skip testing).

### Phase 6 — Reports A/B/C (branch `phase-5-topics`, 2026-12-06)

- Reports screen: choose report **A** (verbatim transcript), **B** (topic summaries with cited times), or **C** (comprehensive: speakers overview with roles/unconfirmed marks and speaking time, topic summaries, full transcript).
- Every report: cover page (project, recording, dates, duration, offline/AI notice), table of contents with page numbers, running header (project · recording), footer "Page X of Y".
- Layout templates: Standard, Compact, Large print. Report label language English or Arabic (Arabic right-aligned); mixed AR/EN text shaped and bidi-ordered; text stays extractable.
- Each export is recorded in `generated_reports` (type, template, path). Save location chosen in a native dialog.
- Not done (owner asked to skip testing): no visual check of AR-only/EN-only/mixed PDFs, no new tests.

### Phase 5 — Topics and summaries (branch `phase-5-topics`, 2026-12-06)

- **Topic segmentation**: lexical-cohesion boundaries (TextTiling-style, Arabic/English normalisation, long pauses add weight). No model needed; minimum topic 4 segments / 45 s.
- **Titles and summaries**: local LLM via llama.cpp (`llama-cpp-python`, MIT) with **Qwen3-1.7B Q8_0 GGUF** (Apache-2.0, `node scripts/fetch-models.mjs --kind llm`, then install in Models). Every summary statement must cite transcript lines; statements without a valid citation are dropped. Citations in the UI jump to that moment in the audio.
- **Editing**: rename topic, merge with next, split at a segment, reorder, edit summary (saved as a new version), regenerate (new AI version), compare versions. Re-analysing asks before replacing renamed titles or edited summaries (`ALREADY_ANALYZED`).
- Without an installed language model, analysis fails with `MODEL_NOT_INSTALLED` — nothing is generated or faked.
- Not done (owner asked to skip testing): no unit/e2e tests for Phase 5, no factual-consistency review on samples. Untested in the running app.

### Phase 4 — Speakers (branch `phase-4-speakers`, 2026-12-06)

- **Noise reduction** (DeepFilterNet3 ONNX): "Reduce noise" on a recording, Low/Medium/High. Writes a separate enhanced file; the original is never changed. Original/Enhanced A/B toggle in the player keeps the playback position.
- **Speaker detection** (sherpa-onnx: Silero VAD + pyannote segmentation 3.0 + speaker embedding), run in an isolated process. Every transcript segment gets a speaker, a speaker confidence and an overlap flag (two speakers each covering ≥ 20% of it). Re-running asks before discarding confirmed roles, renames, merges or reassignments (`ALREADY_DIARIZED`).
- **Speaker management** (project page and Speakers screen): rename, merge (merged speaker kept and listed, with a note when its confirmed role differed), per-segment speaker change, split selected segments into a new speaker.
- **Roles**: "Suggest roles" stores unconfirmed AI suggestions (marked "unconfirmed" in the UI) for speakers without a confirmed role; Confirm, or pick a role yourself. **The keyword list is a placeholder, not real Pilot/GCI rules** (roadmap §6 item 1 still open).
- PDF reports use the speaker names/labels.
- Needs the VAD, segmentation, embedding and denoise models installed through the model manager; without them the job fails with a clear error.
- Not done (owner asked to skip testing): Tasks 6-9 have no new unit tests, no e2e `speakers.spec.ts`, no DER evaluation. Untested in the running app.

### Reports (PDF export) and Settings — branch `reports-settings` (2026-12-06)

- **PDF report** (`reports.export` RPC, `reports:export` channel, Reports screen): pick a project, then Export PDF on any recording. A native save dialog chooses the file; cancelling writes nothing. The PDF holds project name, recording file name, date, duration, then every transcript sentence as `[mm:ss] Speaker: text` (edited text wins over original; display names win over `Speaker N`; `Unknown` before speaker detection). Not-yet-transcribed recordings export a PDF stating "No transcript available yet." Mixed Arabic/English text renders correctly (Noto Sans + Noto Naskh Arabic fallback, reshaped + bidi). Export is read-only and fully offline.
- **Settings screen**: interface language (English / العربية) and appearance (Light / Dark / Match system). Both apply immediately and persist across restarts. Dark palette overrides the `--ovi-*` variables.
- Full flow now works offline: import any audio/video file (FFmpeg decodes the container) → transcribe with an installed Whisper model, language auto-detected → export PDF.

### Phase 3 — Transcription

| Area | What works |
|---|---|
| Model catalog | 4 faster-whisper sizes (`small`, `medium`, `large-v3-turbo`, `large-v3`), MIT-licensed CTranslate2 conversions, fetched by `scripts/fetch-models.mjs`; a hardware-based recommendation (CPU threads, RAM) picks a sane default |
| Model registry | Install from a local package (native folder picker, single-use token, hash/shape verification), list, remove. Accepts both the original manifest shape and the shape `scripts/fetch-models.mjs` actually writes (`files[].name`, no top-level hash/size); `kind`, `name` and `version` are validated and path-traversal-safe before any file is written; a leftover directory from an interrupted install (no matching DB row) is replaced rather than blocking reinstall; the copy itself is atomic (temp dir + rename). The `status` field's schema allows `installed` / `verified` / `invalid`, but only `verified` is ever produced today: nothing re-verifies an installed model later, so `invalid` is unused |
| Model Manager screen | Renderer screen listing installed models, recommended-model badge, install / remove actions, Arabic / English |
| Transcription engine | faster-whisper on CPU; Arabic, English, mixed (code-switched) and auto language detection; runs as a background `transcribe` job like import/export |
| Transcripts | Per-segment storage (start/end time, original text, speaker placeholder, confidence); edit a segment's text, revert to the original; re-transcribing an already-transcribed recording asks for confirmation and reports how many edited segments would be replaced |
| Transcribe dialog | Model / language / vocabulary-prompt picker in the project page, wired to the job queue and job history |
| Transcript panel | Segment list synced to the audio player's position (active segment highlighted while playing, click a segment to seek), inline per-segment edit with a textarea, edited segments marked and revertible |
| Languages | All new screens in English and Arabic, right-to-left layout |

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
| User guide | In-app "User guide" screen: 12 sections, numbered steps, tips, English/Arabic screenshots from a real run (`apps/desktop/e2e/guide-capture.spec.ts`, `OVI_CAPTURE_GUIDE=1`) |

## In-progress features

- None.

## Pending features

- Live transcription (the toggle is shown disabled; batch transcription of imported/recorded audio is implemented).
- Phases 4–7: see `docs/superpowers/plans/2026-12-04-roadmap.md`.

## Known limitations

- Tested on Linux only. Windows is the production target; Windows tests need a Windows machine.
- The FFmpeg build is the rolling `latest` n8.1 build, verified by checksum. The exact build is pinned at packaging (Phase 7). The LGPL source offer and notices are also Phase 7 tasks (see `docs/third-party-licences.md`).
- Damage later than the first 30 seconds of a file is not detected at import; it is found when the file is transcribed.
- Live recordings use the device's sample rate (usually 48 kHz), about 5.5 MB per minute.
- If a project folder cannot be deleted (for example a file locked by another program on Windows), the project rows are still deleted and the folder is left; it is logged.
- Interrupted jobs are not resumed automatically; the user imports again.
- One job runs at a time.
- A recording that mixes Arabic and English is transcribed in one detected language (Whisper detects once per file); with Automatic detection, the English parts of a mostly Arabic recording can come out translated into Arabic. Choose the language manually when one language dominates.
- Topic summaries may be written in a different language from the transcript when segment language tags disagree; they are AI-generated and marked as such.
- The `@angular/build:unit-test` builder used for renderer tests is marked experimental by Angular.
- No owner-supplied recordings exist. Tests use generated tones and Chromium's fake microphone.
- Pilot / GCI classification rules: the owner has no real document yet. Phase 4 will use a placeholder test-demo vocabulary/call-sign set (clearly marked as a demo, not real rules) so the classification feature can be built and tested; it is swapped for the real rules when the owner provides them.
- The NVIDIA GPU on the development machine uses the nouveau driver, so CUDA is unavailable; the app runs in CPU mode.
- Installer packaging is Phase 7. The app runs from source with `npm run dev`.
- Minimum hardware confirmed by the owner: 4-core CPU, 8 GB RAM, no GPU. All performance decisions target this floor.
- No Windows machine available yet for Windows verification; Linux is the only platform tested so far.
- No owner-supplied Pilot / GCI radio recordings exist yet, so real-world transcription accuracy (WER/CER, Arabic/English code-switching) on actual radio-traffic audio is unmeasured. Task 11 evaluates WER/CER on the public FLEURS Arabic/English read-speech benchmark, not on Pilot/GCI radio audio -- it establishes a baseline accuracy figure for faster-whisper on clean read speech, not on this project's real target domain.
- Project backup/restore (`app/projects/archive.py`, Phase 2 code) does not include transcript segments or edits in the exported archive: restoring a project loses all transcription work (edits and the transcript itself) with no warning, and the restored recording is left at its pre-transcription status. Extending the backup format to cover this is deferred past this fix wave.
- Installing `large-v3` (about 3 GB) may still be slow or timeout-prone on the 4-core/8 GB hardware floor even with the longer `models:install` call timeout and atomic copy added in this fix wave -- `small` or `medium` is recommended on that hardware for now.
- The model catalog ships 4 sizes (`small`, `medium`, `large-v3-turbo`, `large-v3`), but only `small` is practical to fetch and test on this machine's bandwidth/disk during development.
- The end-to-end transcription flow (`apps/desktop/e2e/transcription.spec.ts`) runs against the fake engine fixture (`apps/desktop/test/fixtures/fake-engine`, selected with `OVI_ENGINE_DIR`/`OVI_PYTHON`), not real faster-whisper inference. It proves the IPC/UI wiring (import → transcribe → edit → persist) end to end, not transcription quality or real model behaviour — Task 11 covers that.
- The recording screen's "Live transcription" toggle still reads "Available in Phase 3"; batch transcription (import/record, then transcribe) is now available, but the toggle itself stays disabled since live (streaming) transcription is not implemented.

## Test results (2026-12-05, Linux, Zorin OS 18.1, FFmpeg n8.1.4-3-gdda796fddf-20261204)

| Suite | Command | Result |
|---|---|---|
| Shared contracts | `npm run test:contracts` | 25 passed |
| AI engine (pytest) | `npm run test:engine` | 166 passed |
| Electron main (vitest) | `npm run test:main -w apps/desktop` | 64 passed |
| Renderer (Angular + vitest) | `npm run test:renderer -w apps/desktop` | 53 passed |
| End-to-end, online | `npm run e2e` | 20 passed |
| End-to-end, **offline** (network namespace with loopback only) | `node scripts/e2e-offline.mjs` | 20 passed |
| Lint / type-check | `uv run ruff check .`, `npm run typecheck -w apps/desktop`, `ng build` (strict templates) | clean |

`e2e/launch.spec.ts` › "planned screens show an honest empty state" used to assert that the
`transcription` route still renders a `planned-state` placeholder saying "Phase 3". `app.routes.ts`
has routed `transcription` to the real `ModelManagerComponent` since Task 7 (commit `cfd140d`); the
test was fixed to match: it now asserts the Model Manager's own honest empty state
(`models-empty`, shown when no models are installed) for `transcription`, and keeps the original
`planned-state` assertion for `speakers` (still `PlannedScreenComponent`, Phase 4), so the test still
covers both a feature that is now real and a screen that is still genuinely planned.

End-to-end coverage added in Phase 3: create a project, import an audio fixture against the fake AI-engine fixture, select the recording, open the transcribe dialog with one fake installed model, submit, wait for the job to complete, confirm the transcript panel shows the two canned segments, edit one segment's text, and confirm the edit (and the unchanged `originalText`) survives a renderer reload. Then re-transcribe the same (already-transcribed, hand-edited) recording: confirm the replace-confirmation dialog appears, confirm it, wait for the replace job to complete, and confirm the transcript panel refreshes to the new segments without the user's manual reload (the fake engine now refuses `transcription.start` without `replace: true` the same way the real engine does).

End-to-end coverage added in Phase 2: import of WAV / MP3 / M4A / FLAC with exact durations and byte-identical read-only originals; refusal of a fake file; live recording 3 s + pause + 2 s = 5 s; recovery and playback after the app is killed during recording; cancel of a queued import; rename, search, archive, delete; export and restore; playback over `ovi-media://`; refusal of media URLs that are not recordings.

## Real main-flow test (2026-12-07, Linux, real engine and models)

`apps/desktop/e2e/main-flow.spec.ts` (runs with `OVI_REAL_FLOW=1`, window off screen): speech in, Transcribe pressed, PDF exported, PDF text compared with what was said (FLEURS test clips, CC-BY-4.0, whisper-small, automatic language):

| Flow | Words of the speech found in the PDF |
|---|---|
| Upload English audio → Transcribe → PDF | 97% |
| Upload Arabic audio → Transcribe → PDF | 87% |
| Record English from the microphone (speech file as fake microphone) → Transcribe → PDF | 97% |

Fixed while testing: Arabic reports lost Latin text and digits on lines after an all-Arabic line (fpdf2 font state), a blank page after the table of contents, and a cut-off "Contents" title.

## Next development actions

1. Owner review of Phase 3 (`npm run dev`: install a small model, import or record audio, transcribe it, edit a segment).
2. `phase-1-foundation` and `phase-2-audio` are merged into `main`; `phase-3-transcription` is not yet merged. Still open: a Windows machine for Windows verification; the real Pilot / GCI rules (a test-demo placeholder will stand in for Phase 4 until then); Task 11's WER/CER evaluation on real owner-supplied audio.

### Reports/Settings test note (2026-12-06)

Unit: engine 195 passed; desktop main 66, renderer 64 passed. E2E: `reports.spec.ts`, `settings.spec.ts`, `launch.spec.ts` pass when run alone. In one full-suite run `reports.spec.ts` and `recording.spec.ts` (crash recovery) failed; not investigated (testing stopped at the owner's request). Fresh-reviewer branch review still pending.
