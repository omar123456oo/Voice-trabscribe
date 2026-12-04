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
| Content-Security-Policy | `default-src 'self' app:; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob: app:; connect-src 'self' app:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'` |
| Network | Requests with schemes other than `app:`, `file:`, `data:`, `blob:`, `devtools:` are cancelled |
| Navigation | `will-navigate` denied; `window.open` denied; `<webview>` disabled |
| Permissions | Only `media` (microphone, used from Phase 2) is granted; everything else is denied |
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

## 5. Data handling

- Original audio is never modified or overwritten (enforced from Phase 2).
- Logs are stored locally under `<dataDir>/logs`. Logs must not contain transcript text.

## 6. Known gaps (Phase 1)

- Installer code signing: Phase 7.
- Database encryption at rest: not in scope unless the owner requires it.
- Model file integrity checks (SHA-256): Phase 3.

## 7. Reporting

Report security issues to the project owner directly. Do not open public issues for vulnerabilities.
