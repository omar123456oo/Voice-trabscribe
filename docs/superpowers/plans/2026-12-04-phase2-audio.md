# Phase 2 — Audio Management Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Import, validate, store, record, play back and manage audio inside projects, with a background job manager, project management (rename, archive, delete, search, history, export/backup, restore) and crash recovery for live recordings.

**Architecture:** Builds on Phase 1 (`2026-12-04-phase1-foundation.md`). The engine stays the only owner of the database and of `<dataDir>/projects/**`. Long work (import copy, waveform peaks, export, restore) runs in an engine job worker thread and reports progress with JSON-RPC notifications. The renderer never sends file-system paths: main opens native dialogs and hands the engine the chosen paths, and the renderer refers to them by opaque tokens. Audio playback uses a second custom protocol `ovi-media://` that main resolves through the engine and serves with HTTP range support.

**Tech Stack:** Phase 1 stack + FFmpeg/ffprobe 8.1 LGPL static build (BtbN), Web Audio `AudioWorklet` for PCM capture, Python `zipfile`.

**Spec:** `docs/spec/master-requirements.md` §5 Module 2, Module 12, §7 steps 1–3, §8 screens 2–4, 6, 12, §10 (disk checks). Roadmap Phase 2 row.

## Global Constraints

- All Phase 1 constraints still apply (security flags, no network, UTF-8, cross-platform, no mock data, commercial licences).
- **Never overwrite original audio.** Originals are written once to `projects/<projectId>/audio/original/<recordingId><ext>`, then made read-only. No code path opens an original for writing after that.
- The renderer never passes a file-system path to main or the engine. Paths come only from main's native dialogs and are referred to by random tokens (≥128-bit) that expire after 10 minutes.
- Supported import: any file in which ffprobe finds at least one audio stream with duration > 0. Dialog filter lists `wav mp3 m4a flac ogg opus webm aac wma amr mp4` plus "All files".
- Before copying, require free disk ≥ file size + 200 MB; otherwise fail with `INSUFFICIENT_DISK`.
- Live recording: 16-bit PCM WAV, mono, at the device's sample rate (typically 48 kHz). Chunks of ~1 s are appended and flushed so at most ~2 s are lost on a crash. Maximum single-file length 6 h (WAV 4 GB limit); the UI stops recording at the limit with a message.
- Job worker: one job at a time (low-end CPU baseline). Progress notifications at most 4 per second per job.
- FFmpeg location order: `OVI_FFMPEG_DIR` env → `<repo>/vendor/ffmpeg/<platform>-<arch>/` (dev) or `<resources>/ffmpeg/` (packaged, Phase 7) → `PATH`.
- Export archive format `.oviproj` (zip): `manifest.json` (format 1, appVersion, schemaRevision, exportedAt, projectId), `data.json` (rows), `files/…`. Restore always assigns new IDs.

## Review Focus

1. **Corrupt, truncated or non-audio files** (renamed `.txt` → `.mp3`, a video without audio, a 0-byte file): rejected with a clear code before anything is copied. Tests in Task 3.
2. **App killed mid-recording or mid-import:** recording recovered as a playable WAV with status `recovered`; an interrupted import leaves no half-copied original and its job is `failed` with reason `interrupted`. Tests in Tasks 4 and 6.
3. **Path tricks:** zip entries with `../`, absolute paths or symlinks in a restore archive; non-ASCII and spaced source paths on import. Tests in Tasks 3 and 9.
4. **Disk full / huge file:** import of a file bigger than free space fails early with `INSUFFICIENT_DISK`. Test in Task 3 (free-space function injected).
5. **Concurrent actions:** deleting a project while its import job runs; cancelling a job; two imports queued. Tests in Tasks 4 and 8.

---

## File Structure

```
scripts/fetch-ffmpeg.mjs                      download + verify LGPL FFmpeg into vendor/ffmpeg/<platform>-<arch>/
services/ai-engine/app/audio/
  ffmpeg.py        locate ffmpeg/ffprobe, run with timeout
  probe.py         probe(path) -> AudioInfo, validate() error codes
  peaks.py         compute waveform peaks (ffmpeg decode → mono 8 kHz s16) → JSON
  wav.py           streaming WAV writer + header repair for recovery
  storage.py       project/recording paths, safe copy (temp + fsync + rename), read-only marking
services/ai-engine/app/processing/
  jobs.py          JobManager: queue, worker thread, progress, cancel, startup recovery
  handlers.py      job handlers: import_audio, export_project, restore_project
services/ai-engine/app/database/repositories/{recordings.py,jobs.py,projects.py (extend)}
services/ai-engine/app/projects/archive.py    export/restore .oviproj
services/ai-engine/app/database/migrations/versions/0002_*.py  (recordings.note, processing_jobs.result_json)
packages/shared-contracts/src/{models.ts,channels.ts,allowlist.ts}  new DTOs/channels/events
apps/desktop/src/main/{dialogs.ts,path-tokens.ts,media-protocol.ts}
apps/desktop/src/renderer/assets/worklets/pcm-capture.js
apps/desktop/src/renderer/app/modules/
  projects/{project-list,project-detail}/     list/search/archive/rename/delete, detail with recordings + history
  audio/{import-audio,live-recording,audio-player}/
  jobs/processing-monitor/
```

---

### Task 1: FFmpeg provisioning and detection

**Files:** `scripts/fetch-ffmpeg.mjs`, `.gitignore` (`vendor/`), `services/ai-engine/app/audio/ffmpeg.py`, `tests/test_ffmpeg.py`; extend `system.info` with `ffmpeg: { available: boolean, version?: string }`; dashboard readiness row "Audio tools".

**Interfaces — Produces:**
- `ffmpeg.locate() -> FfmpegPaths | None` (`ffmpeg`, `ffprobe` absolute paths); `ffmpeg.run(args: list[str], timeout: float) -> CompletedProcess` raising `EngineError("FFMPEG_MISSING")` when absent.
- Engine receives `OVI_FFMPEG_DIR` from main (`resolveFfmpegDir(isPackaged, env, info)` in `engine-process.ts` sibling).
- `fetch-ffmpeg.mjs [--platform linux|win32]`: downloads `ffmpeg-n8.1-latest-{linux64|win64}-lgpl-8.1.{tar.xz|zip}` from BtbN `latest` release, verifies SHA-256 against the release `checksums.sha256`, extracts `ffmpeg` and `ffprobe` (+ LICENSE) into `vendor/ffmpeg/<platform>-x64/`.

- [ ] Tests: `test_locate_prefers_env_dir`, `test_locate_returns_none_when_missing` (empty env, PATH cleared), `test_run_raises_ffmpeg_missing`, `test_system_info_reports_ffmpeg`.
- [ ] Run fetch script; `vendor/ffmpeg/linux-x64/ffprobe -version` prints 8.1. Commit.

### Task 2: Contracts for Phase 2

**Files:** `packages/shared-contracts/src/*`, tests.

**Produces:**
```ts
RecordingDto { id; projectId; source: 'import'|'live'; fileName; format; codec; durationMs; sampleRate; channels; sizeBytes; status: 'imported'|'recording'|'recovered'|'processing'|'processed'|'failed'; note: string|null; createdAt }
AudioCandidateDto { token; fileName; sizeBytes; ok: boolean; error?: { code; message }; info?: { format; codec; durationMs; sampleRate; channels } }
JobDto { id; projectId; recordingId: string|null; jobType: 'import_audio'|'export_project'|'restore_project'; status: 'queued'|'running'|'completed'|'failed'|'cancelled'; progress: number(0..1); stage: string|null; errorMessage: string|null; createdAt; startedAt: string|null; finishedAt: string|null }
PeaksDto { recordingId; samplesPerSecond: number; peaks: number[] /* 0..1 */ }
```
Channels (request → response): `projects:get {id}`→ProjectDto; `projects:list` gains `query?: string(≤200)`, `status?: 'active'|'archived'|'all'`; `projects:rename {id,name}`; `projects:set-archived {id, archived}`; `projects:delete {id}`→`{ok:true}`; `audio:pick-files {}`→`AudioCandidateDto[]` (main opens dialog); `audio:import {projectId, tokens: string[1..50]}`→`JobDto[]`; `recordings:list {projectId}`→`RecordingDto[]`; `recordings:peaks {id}`→PeaksDto; `recording:start {projectId, sampleRate: 8000..192000, channels: 1}`→RecordingDto; `recording:append {recordingId, seq: int≥0, pcm: Uint8Array ≤ 2 MB, even length}`→`{bytes}`; `recording:finish {recordingId}`→RecordingDto; `recording:discard {recordingId}`; `jobs:list {projectId?, status?, limit?}`→JobDto[]; `jobs:cancel {id}`→JobDto; `projects:export {id}`→JobDto|null (main save dialog; null when cancelled); `projects:restore {}`→JobDto|null (main open dialog). Events: `jobs:updated` (JobDto).

- [ ] Tests: `recording:append rejects odd-length pcm`, `audio:import rejects empty tokens`, `projects:list accepts query and status`, `jobs:updated payload validates`. Commit.

### Task 3: Probe, validation, storage, import job

**Files:** `audio/probe.py`, `audio/storage.py`, `audio/peaks.py`, `processing/handlers.py` (import), `repositories/recordings.py`, migration `0002` (`recordings.note TEXT NULL`, `processing_jobs.result_json TEXT NULL`), methods `audio.probe`, `audio.import`, `recordings.list`, `recordings.peaks`, `recordings.path`; `tests/conftest.py` fixture `audio_fixtures(tmp_path)` that generates with ffmpeg: `tone.wav`, `tone.mp3`, `tone.m4a`, `tone.flac`, `stereo_44k.wav`, `silence_video.mp4` (video, no audio), `fake.mp3` (text bytes), `empty.wav` (0 bytes), `truncated.mp3` (first 300 bytes).

**Interfaces — Produces:**
- `probe(path: Path) -> AudioInfo(format, codec, duration_ms, sample_rate, channels, size_bytes)`; raises `EngineError` with codes `FILE_NOT_FOUND`, `EMPTY_FILE`, `NOT_AUDIO` (no audio stream), `CORRUPT_FILE` (ffprobe fails / duration ≤ 0).
- `storage.recording_dir(data_dir, project_id) -> Path`; `storage.copy_original(src, dst, on_progress, should_cancel) -> sha256` (writes `dst.part`, fsync, rename; removes `.part` on failure/cancel; marks read-only).
- `peaks.compute(path, samples_per_second=50) -> list[float]` saved to `projects/<pid>/audio/derived/<rid>.peaks.json`.
- Import job stages: `copying` (0–0.8) → `analysing` (0.8–1.0, peaks). Recording row created at job start with status `processing`; `imported` at success; on failure row and files removed.

- [ ] Tests: `test_probe_each_supported_format` (wav/mp3/m4a/flac: durations within ±100 ms of 2000, sample rate, channels), `test_probe_rejects_fake_empty_truncated_and_videoonly` (codes exact), `test_copy_original_is_readonly_and_hash_matches`, `test_copy_cancel_leaves_no_files`, `test_import_insufficient_disk` (free-space fn injected), `test_import_source_path_with_space_and_arabic`, `test_import_job_creates_recording_and_peaks`, `test_recordings_path_never_returns_outside_data_dir`.
- [ ] FAIL → implement → PASS. Commit.

### Task 4: Job manager

**Files:** `processing/jobs.py`, `repositories/jobs.py`, methods `jobs.list`, `jobs.cancel`, engine startup recovery; `main.py` wiring (manager started after DB init, stopped before exit).

**Interfaces — Produces:**
- `JobManager(db, data_dir, notify)`: `submit(job_type, project_id, params, recording_id=None) -> JobDto`; `cancel(job_id) -> JobDto` (queued → `cancelled` immediately; running → cooperative flag, handler raises `JobCancelled` at next check); `recover_interrupted()` marks `running` jobs `failed` with `error_message='Interrupted: the application closed while this job was running'` and runs each handler's cleanup; `stop(timeout=10)`.
- Handler signature: `handler(ctx: JobContext) -> dict | None` where `ctx.progress(fraction, stage)`, `ctx.check_cancelled()`, `ctx.params`, `ctx.db`, `ctx.data_dir`.
- Notification `job.updated` with JobDto; throttled to ≤4/s except state changes (always sent).

- [ ] Tests: `test_jobs_run_one_at_a_time_in_order`, `test_cancel_queued_job`, `test_cancel_running_job_cleans_up`, `test_failed_handler_records_message`, `test_recover_interrupted_marks_failed`, `test_progress_notifications_throttled`, `test_delete_project_cancels_its_jobs`.
- [ ] FAIL → implement → PASS. Commit.

### Task 5: Main-process dialogs, path tokens, media protocol

**Files:** `apps/desktop/src/main/{path-tokens.ts,dialogs.ts,media-protocol.ts}`, `register-ipc.ts` (special handlers for `audio:pick-files`, `audio:import`, `projects:export`, `projects:restore`; event forwarding `job.updated` → `jobs:updated`), `security.ts` (allow `ovi-media:`; CSP `media-src` adds `ovi-media:`), tests.

**Interfaces — Produces:**
- `PathTokenStore` (`issue(path) -> token`, `resolve(token) -> path | null`, TTL 10 min, single use on import).
- `audio:pick-files`: `dialog.showOpenDialog({ properties: ['openFile','multiSelections'], filters })` → for each path `engine.audio.probe` → `AudioCandidateDto` with token.
- `ovi-media://recording/<id>/original` and `/peaks` → engine `recordings.path {id, variant}` → stream file; supports `Range: bytes=a-b` (206, `Content-Range`, `Accept-Ranges: bytes`), 416 for bad ranges, 404 when missing. Never serves a path outside `<dataDir>/projects`.

- [ ] Tests: `token store expires and is single-use`, `range parser handles a-b, a-, -n and rejects invalid`, `media protocol refuses paths outside projects dir`, `ipc audio:import resolves tokens and drops unknown ones`, `job.updated notification forwarded as jobs:updated`. Commit.

### Task 6: Live recording (engine + renderer)

**Files:** `audio/wav.py`, `repositories/recordings.py` (live), methods `recordings.start_live`, `recordings.append`, `recordings.finish_live`, `recordings.discard_live`, startup `recover_live_recordings()`; renderer `assets/worklets/pcm-capture.js`, `modules/audio/live-recording/*`, `core/recorder.service.ts`.

**Interfaces — Produces:**
- `WavAppender(path, sample_rate, channels)`: writes 44-byte header with placeholder sizes, `append(pcm: bytes, seq: int)` (rejects out-of-order seq with `EngineError('CHUNK_OUT_OF_ORDER')`), flush + `os.fsync` every chunk, `close()` patches header; `repair_header(path) -> duration_ms` for recovery.
- Recording file path `projects/<pid>/audio/original/<rid>.wav` written while status `recording`; on finish: sha256, read-only, probe, peaks, status `imported`. Startup: every `recording` row → `repair_header`, status `recovered`, note `Recovered after the application closed unexpectedly`; 0-byte audio → row removed.
- `RecorderService` (renderer): `devices: Signal<MediaDeviceInfo[]>` refreshed on `devicechange`; `start(projectId, deviceId)`, `pause()`, `resume()`, `stop()`, `elapsedMs: Signal<number>`, `level: Signal<number /*0..1 RMS*/>`, `state: Signal<'idle'|'recording'|'paused'|'stopping'|'error'>`. Pausing stops sending chunks (paused audio is not recorded); the timer pauses too. Live transcription toggle is shown disabled with "Available in Phase 3".

- [ ] Engine tests: `test_wav_appender_writes_valid_header`, `test_append_out_of_order_rejected`, `test_repair_header_after_crash` (write chunks, kill without close, repair, probe OK), `test_startup_recovers_live_recording`, `test_finish_live_marks_readonly_and_imported`.
- [ ] Renderer tests: `recorder pause stops timer and chunk sending`, `level meter maps RMS to 0..1`, `shows device-missing state when no audioinput devices`. Commit.

### Task 7: Playback and waveform

**Files:** `modules/audio/audio-player/*` (component), `shared/waveform.component.ts` (canvas, RTL-safe: time always flows left→right).

**Produces:** `<ovi-audio-player [recording]>`: play/pause, seek (click on waveform or slider), speed 0.5/0.75/1/1.25/1.5/2, current/total time `HH:MM:SS`, keyboard: Space play/pause, ←/→ ±5 s. Source `ovi-media://recording/<id>/original`.

- [ ] Tests: `formats time as HH:MM:SS`, `speed menu sets playbackRate`, `waveform click seeks proportionally`, `arrow keys seek ±5 s`. Commit.

### Task 8: Projects module and processing monitor

**Files:** `repositories/projects.py` (get, rename, set_archived, delete with files + job cancel, list with query/status), methods; renderer `projects/project-list`, `projects/project-detail` (recordings table: name, duration, format, channels, sample rate, size, status/note; player; Import audio; Record; Export; history tab = jobs of the project), `audio/import-audio` (candidate preview with metadata + errors, Import selected), `jobs/processing-monitor` (all jobs, live progress, Cancel, error text); routes `projects`, `projects/:id`, `import`, `recording/new`, `jobs`; dashboard "Jobs in progress" links to `/jobs`; nav "Import audio"/"New recording" ask for a project when none is selected.

- [ ] Engine tests: `test_list_query_matches_arabic_substring`, `test_rename_validates`, `test_archive_hides_from_default_list`, `test_delete_removes_rows_and_files_even_readonly`, `test_get_unknown_returns_not_found`.
- [ ] Renderer tests: `project list filters by search text`, `delete asks for confirmation with project name`, `import preview shows metadata and per-file errors`, `processing monitor updates progress from jobs:updated`. Commit.

### Task 9: Export / backup and restore

**Files:** `projects/archive.py`, handlers `export_project`, `restore_project`, tests.

**Produces:** `export(project_id, dest_path, ctx)`; `restore(archive_path, ctx) -> new_project_id`. Restore validates manifest (`format == 1`, `schemaRevision <= current`), rejects entries with absolute paths, `..`, drive letters, or symlink mode bits (`ARCHIVE_UNSAFE`), remaps every UUID, restores originals read-only, name kept (UI shows "(restored)" suffix only if a project with the same name exists).

- [ ] Tests: `test_export_restore_roundtrip_new_ids_same_content` (hashes equal), `test_restore_rejects_traversal_entry`, `test_restore_rejects_newer_schema`, `test_restore_cancel_leaves_nothing`, `test_export_includes_recordings_and_jobs_history`. Commit.

### Task 10: End-to-end acceptance and documentation

**Files:** `apps/desktop/e2e/{audio-import.spec.ts,recording.spec.ts,projects.spec.ts}`, e2e fixture generation (ffmpeg in `globalSetup`), main switch `OVI_E2E_FAKE_MEDIA=1` → `--use-fake-device-for-media-stream --use-fake-ui-for-media-stream` (ignored when packaged); docs: DATABASE_DESIGN (0002), ipc-spec, ARCHITECTURE (jobs, media protocol, tokens), SECURITY (tokens, archive checks), DEVELOPMENT_STATUS, third-party-licences (FFmpeg LGPL).

- [ ] E2E: import wav/mp3/m4a/flac into a project → 4 recordings with correct durations; `fake.mp3` shows `NOT_AUDIO` and is not imported; original file on disk is read-only and byte-identical to source.
- [ ] E2E: record 3 s with fake device → pause 1 s → resume 2 s → stop → recording duration 5 s ± 0.5 s; plays back.
- [ ] E2E: start recording, kill the Electron process (`app.process().kill('SIGKILL')`), relaunch → recording listed as recovered and plays.
- [ ] E2E: cancel a queued import; rename, archive, search, delete project; export then restore project → restored copy has the same recordings.
- [ ] All suites online and offline (`scripts/e2e-offline.mjs`). Update DEVELOPMENT_STATUS with real results. Commit.

## Phase 2 acceptance criteria

All unit suites and Task 10 E2E pass online and offline on Linux; originals verified byte-identical and read-only; crash recovery demonstrated; docs updated.
