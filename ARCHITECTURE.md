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
  projects/<projectId>/    audio and generated files (from Phase 2)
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
