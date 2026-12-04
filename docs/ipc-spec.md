# IPC and Engine API Specification

This document describes the two interfaces in the application:

1. **Renderer ↔ main** (Electron IPC through the preload bridge).
2. **Main ↔ AI engine** (JSON-RPC 2.0 over the engine's stdin/stdout).

The source of truth for request and response shapes is `packages/shared-contracts/src/`. If this document and the code disagree, the code is correct and this document must be fixed.

## 1. Renderer bridge

The preload script exposes one frozen object, `window.ovi`:

| Member | Signature | Notes |
|---|---|---|
| `invoke` | `(channel, payload) => Promise<IpcResult<T>>` | Unknown channels resolve to `{ ok: false, error: { code: 'FORBIDDEN' } }` without reaching main |
| `on` | `(event, callback) => unsubscribe` | Only events in `IPC_EVENTS` are accepted |
| `platform` | `string` | `process.platform` of the host |

Every `invoke` resolves (it never rejects for application errors) to:

```ts
type IpcResult<T> = { ok: true; data: T } | { ok: false; error: { code: string; message: string } };
```

## 2. Channels

| Channel | Request | Response | Engine method |
|---|---|---|---|
| `system:status` | `{ restart?: boolean }` | `EngineStatusDto` | none (answered by main; `restart: true` restarts the engine first) |
| `system:info` | `{}` | `SystemInfoDto` | `system.info` |
| `projects:create` | `{ name: string (trimmed, 1–200), description?: string (≤ 2000) }` | `ProjectDto` | `projects.create` |
| `projects:list` | `{ limit?: 1–500, includeArchived?: boolean, query?: string ≤ 200, status?: 'active' \| 'archived' \| 'all' }` | `ProjectDto[]` | `projects.list` |
| `projects:get` | `{ id }` | `ProjectDto` | `projects.get` |
| `projects:rename` | `{ id, name }` | `ProjectDto` | `projects.rename` |
| `projects:set-archived` | `{ id, archived: boolean }` | `ProjectDto` | `projects.set_archived` |
| `projects:delete` | `{ id }` | `{ ok: true }` | `projects.delete` (cancels the project's jobs, discards a recording in progress, removes rows and folder) |
| `projects:export` | `{ id }` | `JobDto \| null` | main shows a save dialog, then `projects.export { projectId, destPath }`; `null` when cancelled |
| `projects:restore` | `{}` | `JobDto \| null` | main shows an open dialog, then `projects.restore { archivePath }`; `null` when cancelled |
| `audio:pick-files` | `{}` | `AudioCandidateDto[]` | main shows an open dialog (max 50 files) and calls `audio.probe { path }` per file; each result carries a **token**, never the path |
| `audio:import` | `{ projectId, tokens: string[1–50] }` | `JobDto[]` | main resolves tokens to paths (unknown or expired tokens are dropped; none left → `SELECTION_EXPIRED`), then `audio.import { projectId, paths }` |
| `recordings:list` | `{ projectId }` | `RecordingDto[]` | `recordings.list` |
| `recordings:peaks` | `{ id }` | `PeaksDto` | `recordings.peaks` |
| `recording:start` | `{ projectId, sampleRate: 8000–192000, channels: 1 }` | `RecordingDto` (status `recording`) | `recordings.start_live` |
| `recording:append` | `{ recordingId, seq ≥ 0, pcm: Uint8Array (16-bit LE, even length, ≤ 2 MiB) }` | `{ bytes }` (total data bytes) | main base64-encodes `pcm` → `recordings.append` |
| `recording:finish` | `{ recordingId }` | `RecordingDto` (status `imported`) | `recordings.finish_live` |
| `recording:discard` | `{ recordingId }` | `{ ok: true }` | `recordings.discard_live` |
| `jobs:list` | `{ projectId?, status?, limit?: 1–500 }` | `JobDto[]`, newest first | `jobs.list` |
| `jobs:cancel` | `{ id }` | `JobDto` | `jobs.cancel` (queued → cancelled at once; running → cancelled at the next check) |
| `dashboard:stats` | `{}` | `DashboardStatsDto` | `dashboard.stats` |
| `settings:get` | `{}` | `{ 'ui.language'?: 'en' \| 'ar', 'ui.theme'?: 'light' \| 'dark' \| 'system' }` | `settings.get` |
| `settings:set` | `{ key: 'ui.language', value: 'en' \| 'ar' }` or `{ key: 'ui.theme', value: 'light' \| 'dark' \| 'system' }` | settings map | `settings.set` |

Request objects are strict: unknown keys are rejected.

## 3. Events (main → renderer)

| Event | Payload | When |
|---|---|---|
| `engine:status-changed` | `EngineStatusDto` | Every engine state change |
| `jobs:updated` | `JobDto` | Engine `job.updated` notification, validated by main: on every state change, and progress at most every 0.25 s per job |

## 3a. Media protocol

The renderer plays audio from `ovi-media://recording/<recordingId>/original` (and reads `/peaks`). Main asks the engine for the path (`recordings.path { id, variant }`), resolves symlinks and serves the file only if its real path is inside `<dataDir>/projects`. `Range: bytes=a-b`, `a-` and `-n` are supported (206 with `Content-Range`); invalid ranges return 416; anything else returns 404. The scheme has no CORS headers, so page scripts cannot read it with `fetch`; `<audio>` elements can play it.

`EngineStatusDto.state` is one of `starting`, `ready`, `error`, `stopped`.

## 4. Error codes returned to the renderer

| Code | Meaning |
|---|---|
| `FORBIDDEN` | Unknown channel, or the sender is not `app://ovi/` |
| `INVALID_INPUT` | The request failed schema validation (main), or the engine rejected parameters (`-32602`) |
| `ENGINE_UNAVAILABLE` | The engine is not in the `ready` state, or it exited during the request |
| `ENGINE_TIMEOUT` | The engine did not answer within 30 seconds |
| `ENGINE_BAD_RESPONSE` | The engine answered with data that fails the response schema |
| `ENGINE_ERROR` | Other engine-side error |
| `NOT_SUPPORTED` | The engine does not know the method (`-32601`) |
| `INTERNAL` | Unexpected error in main (details are logged, not returned) |
| `SELECTION_EXPIRED` | `audio:import` tokens are unknown, used or older than 10 minutes |
| Application codes | From `EngineError(code, message)` in the engine (`-32000`, `data.code`): `NOT_FOUND`, `FILE_NOT_FOUND`, `EMPTY_FILE`, `NOT_AUDIO`, `CORRUPT_FILE`, `FFMPEG_MISSING`, `FFMPEG_TIMEOUT`, `INSUFFICIENT_DISK`, `DISK_FULL`, `CHUNK_OUT_OF_ORDER`, `NOT_RECORDING`, `EMPTY_RECORDING`, `BUSY`, `ARCHIVE_INVALID`, `ARCHIVE_UNSAFE`, `ARCHIVE_NEWER`, `ARCHIVE_CORRUPT` |

## 5. Engine protocol

- Transport: the engine's stdin (requests) and stdout (responses and notifications). UTF-8. One JSON object per line. CRLF is accepted on input.
- The engine never writes anything else to stdout. File descriptor 1 is redirected to stderr at startup.
- Start command: `python -m app.main --data-dir <dataDir> [--log-level INFO]`, working directory `services/ai-engine`.
- On startup the engine runs database migrations and sends:

```json
{"jsonrpc":"2.0","method":"engine.ready","params":{"engineVersion":"0.1.0","schemaRevision":"0002"}}
```

- Shutdown: `system.shutdown` (the engine replies, then exits with code 0), or end of stdin. Main kills the process if it has not exited 5 seconds after the request.

### Engine methods

| Method | Params | Result |
|---|---|---|
| `system.ping` | `{}` | `{ "pong": true }` |
| `system.info` | `{}` | `SystemInfoDto` |
| `system.shutdown` | `{}` | `{ "ok": true }`, then exit |
| `projects.create` | `{ name, description? }` | `ProjectDto` |
| `projects.list` | `{ limit?, includeArchived?, query?, status? }` | `ProjectDto[]`, newest `updatedAt` first; `query` matches name or description (substring, wildcards escaped) |
| `projects.get` / `projects.rename` / `projects.set_archived` / `projects.delete` | see channels | |
| `projects.export` | `{ projectId, destPath }` (absolute, existing folder, ends in `.oviproj`) | `JobDto` (`export_project`) |
| `projects.restore` | `{ archivePath }` | `JobDto` (`restore_project`, `projectId` null until it completes) |
| `audio.probe` | `{ path }` | `{ fileName, sizeBytes, ok, info? , error? }` |
| `audio.import` | `{ projectId, paths: string[1–50] }` | `JobDto[]`, one `import_audio` job per path |
| `recordings.list` / `recordings.peaks` | see channels | |
| `recordings.path` | `{ id, variant: 'original' \| 'peaks' }` | `{ path }` (absolute; only used by main's media protocol) |
| `recordings.start_live` / `append` / `finish_live` / `discard_live` | see channels; `append.pcm` is base64 | |
| `jobs.list` / `jobs.cancel` | see channels | |

### Engine notifications

| Notification | Params |
|---|---|
| `engine.ready` | `{ engineVersion, schemaRevision }` |
| `job.updated` | `JobDto` |
| `dashboard.stats` | `{}` | `DashboardStatsDto` |
| `settings.get` | `{}` | settings map |
| `settings.set` | `{ key, value }` | settings map after the change |

### JSON-RPC error codes

| Code | Meaning |
|---|---|
| `-32700` | Parse error (the line is not JSON). The server continues. |
| `-32600` | Invalid request shape |
| `-32601` | Method not found |
| `-32602` | Invalid params |
| `-32603` | Internal error (details are logged to stderr only) |
| `-32000` | Application error; `error.data.code` holds the application code |

## 6. Adding a channel

1. Add the channel to `IPC_CHANNELS` in `packages/shared-contracts/src/allowlist.ts`.
2. Add its request and response schemas to `ipcContract` and its engine method to `ENGINE_METHOD` in `channels.ts`.
3. Register the engine method in `services/ai-engine/app/api/methods.py`, validating params and raising `InvalidParams` on bad input.
4. Add tests on both sides, then update this document.
