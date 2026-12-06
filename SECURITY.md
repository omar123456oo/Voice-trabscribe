# Security

## 1. Principles

- All processing runs on the local machine. No user data leaves it.
- No telemetry, analytics or automatic uploads.
- No component opens a network listener.
- The renderer has no access to Node.js or the file system.

## 2. Electron controls

| Control | Setting |
|---|---|
| `contextIsolation` | `true` |
| `nodeIntegration` | `false` |
| `sandbox` | `true` |
| `webSecurity` | `true` (default) |
| Page origin | `app://ovi/` custom protocol; no `file://` page loads |
| Content-Security-Policy | `default-src 'self' app:; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; media-src 'self' blob: app: ovi-media:; connect-src 'self' app: ovi-media:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'` |
| Network | Requests with schemes other than `app:`, `ovi-media:`, `file:`, `data:`, `blob:`, `devtools:`, `chrome-extension:` are cancelled |
| Navigation | `will-navigate` denied; `window.open` denied; `<webview>` disabled |
| Permissions | Only `media` (microphone for live recording) is granted; everything else is denied |
| Inline scripts | Forbidden by the CSP. Angular's critical-CSS inlining is turned off because it loads stylesheets through an inline `onload` handler (`angular.json` → `optimization.styles.inlineCritical: false`) |

## 3. IPC controls

- The preload exposes exactly `window.ovi.invoke`, `window.ovi.on` and `window.ovi.platform`.
- The preload refuses channels that are not in the allowlist in `packages/shared-contracts`.
- The main process checks again: unknown channel, sender frame not on `app://ovi/`, or a payload that fails its zod schema → the request is rejected and the engine is not called.
- Engine responses are also validated against the response schema before they reach the renderer.
- Errors return `{ ok: false, error: { code, message } }`. Stack traces are logged, not sent to the renderer.

## 4. Engine controls

- Communication only over the child process's stdin/stdout (see ADR 0001).
- `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1` are set at spawn.
- Parameters are validated in each RPC method; invalid input returns JSON-RPC error `-32602`.
- SQL uses SQLAlchemy parameter binding only.

## 5. File access

- **Path tokens.** The renderer never receives or sends file paths. Files chosen in a native dialog are represented by random 192-bit tokens that expire after 10 minutes and work once. A compromised renderer therefore cannot make the engine read an arbitrary file.
- **Media protocol.** `ovi-media://recording/<uuid>/<original|peaks>` accepts only a UUID and a fixed variant. The engine maps it to a path; main resolves symlinks with `realpath` and serves the file only if it is inside `<dataDir>/projects`. No CORS headers are sent.
- **Backup restore.** Archive entries with absolute paths, `..`, empty or `.` segments, drive letters, backslashes, NUL bytes, symlink mode bits or unexpected top-level names are refused (`ARCHIVE_UNSAFE`) before anything is written. Declared sizes are checked against free disk space. Audio hashes must match. All IDs are replaced. Files are unpacked into a staging folder that is removed on any failure or cancel. Backups from a newer schema revision are refused.
- **Export.** The destination comes from a native save dialog in main and must end in `.oviproj`; the file is written as `.part` and renamed only when complete.

## 6. Data handling

- Original audio is never modified or overwritten. Imports are copied (via `.part`, fsync, atomic rename) and set read-only; live recordings are set read-only when finished or recovered. Waveform peaks and later derived files are separate files.
- Deleting a project removes its rows and its folder, including read-only originals, after a confirmation that names the project.
- Logs are stored locally under `<dataDir>/logs`. Logs must not contain transcript text.

## 7. Known gaps

- Installer code signing: Phase 7.
- Database encryption at rest: not in scope unless the owner requires it.
- Model file integrity checks (SHA-256): Phase 3.
- FFmpeg binaries are verified against the release checksum when fetched; the version is pinned at packaging time (Phase 7).

## 8. Reporting

Report security issues to the project owner directly. Do not open public issues for vulnerabilities.

## Phase 7 security review notes (2026-12-06)

- New engine inputs since Phase 3 (speakers, roles, topics, reports) validate every RPC parameter: ids length-limited,
  enums checked, free text length-limited; renderer requests are also zod-validated in the main process.
- Report export writes only to a path chosen in the native save dialog; the engine requires an absolute `.pdf`
  path in an existing writable folder and writes through a temporary file + rename.
- The LLM (llama.cpp) runs in-process with a local GGUF file only; it has no tool use and no network access.
  Its output is treated as untrusted text: parsed as JSON, citations checked against the topic's own segment ids,
  uncited statements dropped.
- Speaker diarization runs in a separate spawned process because sherpa-onnx can hard-exit on a bad model.
- Model packages are hash-verified before copy; names/kinds are restricted to safe path segments.
- The installer bundles its own Python runtime and FFmpeg; nothing is downloaded at run time.
- Open items: code signing for the Windows installer; full checklist in `docs/offline-verification.md` not yet run.
