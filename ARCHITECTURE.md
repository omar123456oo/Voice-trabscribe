# Software Architecture

## 1. Overview

The application has three processes. All of them run on the user's machine.

```
┌────────────────────────── Electron ──────────────────────────┐
│                                                              │
│  Renderer (Angular, sandboxed)                               │
│     │  window.ovi.invoke(channel, payload)                   │
│     ▼                                                        │
│  Preload (contextBridge, channel allowlist)                  │
│     │  ipcRenderer.invoke                                    │
│     ▼                                                        │
│  Main process                                                │
│     ├─ IPC handlers: sender check + zod validation           │
│     ├─ Security: CSP, network block, navigation guards       │
│     └─ EngineProcess / EngineClient                          │
│            │ JSON-RPC 2.0, one JSON object per line          │
└────────────┼─────────────────────────────────────────────────┘
             │ stdin / stdout (no network socket)
             ▼
   Python AI engine (services/ai-engine)
      ├─ RPC server and method registry
      ├─ SQLite database (SQLAlchemy + Alembic), single writer
      ├─ Job manager (one worker thread, queue persisted in processing_jobs)
      ├─ Audio: FFmpeg/ffprobe (LGPL build), storage, peaks, live WAV writer
      └─ AI modules (added from Phase 3)
```

## 2. Process responsibilities

| Process | Responsibilities | Must not |
|---|---|---|
| Renderer | UI, state, user input | Access Node.js, the file system or the network |
| Preload | Expose `window.ovi` with `invoke`, `on`, `platform` | Expose `ipcRenderer` or any Node.js API |
| Main | Window lifecycle, security policy, IPC validation, engine supervision, logging | Run AI workloads or write to SQLite |
| AI engine | Database, audio and AI processing, reports | Open network sockets or download anything |

## 3. Key decisions

- [ADR 0001](docs/adr/0001-stdio-jsonrpc.md): engine communication uses JSON-RPC 2.0 over stdio.
- [ADR 0002](docs/adr/0002-engine-owns-database.md): the Python engine is the only database writer.
- [ADR 0003](docs/adr/0003-offline-enforcement.md): offline behaviour is enforced, not only assumed.

## 4. Data locations

The data directory is `app.getPath('userData')`, unless the `OVI_DATA_DIR` environment variable is set. It contains:

```
<dataDir>/
  database/ovi.db          SQLite database
  projects/<projectId>/
    audio/original/<recordingId><ext>     original audio, read-only once complete
    audio/derived/<recordingId>.peaks.json waveform peaks (50 per second)
  projects/.restore-<jobId>/              staging folder of a running restore
  logs/main.log            Electron main process log
  logs/engine.log          AI engine log
```

The database stores file paths relative to the data directory. Audio is never stored in the database.

## 5. Platform targets

The production target is Windows. Development runs on Linux. All code uses platform-neutral path handling, UTF-8 on every stream, and no POSIX signals for engine shutdown.

## 6. Startup sequence

1. Main creates the data and log directories.
2. Main registers the `app://` protocol, applies the security policy and registers IPC handlers.
3. Main spawns the engine with `--data-dir <dataDir>`.
4. The engine runs `alembic upgrade head`, then sends the `engine.ready` notification.
5. Main forwards engine state changes to the renderer as `engine:status-changed` events.
6. The renderer loads the dashboard with `dashboard:stats`.

If the engine exits unexpectedly, main restarts it up to 3 times within 60 seconds (backoff 1 s, 2 s, 4 s). After that the engine state is `error` and the UI shows a Retry action.

## 7. Background jobs (Phase 2)

Long work runs as a job: `import_audio`, `export_project`, `restore_project` (later: transcription and other AI steps).

- `JobManager.submit` stores the job as `queued` and wakes the single worker thread. The worker takes the oldest queued job. One job runs at a time, which suits the 4-core / 8 GB target.
- A handler receives a `JobContext` (params, database, data directory, `progress(fraction, stage)`, `check_cancelled()`). Progress is sent as `job.updated` at most every 0.25 s; state changes are always sent. Main validates these and forwards them as `jobs:updated`.
- Cancel: a queued job is cancelled at once; a running job stops at its next `check_cancelled()` and its handler removes partial files.
- Crash safety: at start, jobs still marked `running` are set to `failed` ("Interrupted…") and their cleanup runs (partial import, export `.part` file, restore staging folder). Jobs are not resumed automatically.

## 8. Audio paths and files

- **Import:** the renderer never sees file paths. `audio:pick-files` opens a native dialog in main, the engine probes each file, and main returns single-use tokens (10-minute lifetime). `audio:import` turns tokens back into paths. The import job validates the file again, checks free disk space, copies it via a `.part` file with fsync and atomic rename, makes it read-only, hashes it and computes peaks.
- **Live recording:** an AudioWorklet in the renderer converts the microphone signal to 16-bit mono PCM chunks (4 per second) at the device rate. Chunks go `recording:append` → main (base64) → engine, in order (`seq`). The engine appends them to the WAV file and fsyncs each chunk, so everything acknowledged is on disk. Pausing stops sending. At the next start after a crash, recordings left in `recording` get their WAV header repaired and become `recovered`.
- **Playback:** `ovi-media://` streams files with HTTP range support (see `docs/ipc-spec.md` §3a).
- **Backup:** `.oviproj` is a zip with `manifest.json`, `data.json` and `files/`. Restore validates every entry and the schema revision, unpacks into a staging folder, verifies hashes, assigns new IDs and only then moves the folder into place and inserts the rows.
