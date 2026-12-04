# Development Guide

## 1. Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Node.js | 22 or later | |
| uv | 0.13 or later | Manages the Python 3.12 environment for the engine |
| FFmpeg | any recent | Needed from Phase 2. Linux: `sudo apt install ffmpeg`. Windows: LGPL build |

Run `node scripts/check-env.mjs` to check.

## 2. Repository layout

```
apps/desktop/                Electron main, preload and Angular renderer
packages/shared-contracts/   IPC channel allowlist, zod schemas, DTO types
services/ai-engine/          Python engine: RPC server, database, AI modules
scripts/                     Cross-platform Node scripts
docs/                        ADRs, IPC spec, plans
models/  storage/            Local only, never committed
```

## 3. Common commands

| Command | Purpose |
|---|---|
| `npm install` | Install Node dependencies for all workspaces |
| `npm run engine:setup` | Create `services/ai-engine/.venv` with `uv sync` |
| `npm run dev` | Build and launch the app |
| `npm test` | All unit tests |
| `npm run e2e` | End-to-end tests with Playwright against the built app |
| `node scripts/e2e-offline.mjs` | End-to-end tests inside a network namespace with only loopback (Linux; needs `unshare` and `ip`) |

Build before running end-to-end tests: `npm run build`.

## 4. Conventions

- TypeScript `strict` mode. Python type hints, `ruff` for linting.
- Every behaviour change starts with a failing test.
- Never hardcode machine-specific paths. Use `path.join` / `pathlib`.
- All text is UTF-8. Test with Arabic strings.
- Engine stdout is reserved for JSON-RPC. Log with the `logging` module.
- New dependencies need a commercial-compatible licence. Record them in `docs/third-party-licences.md`.
- New IPC channels: add to `packages/shared-contracts`, then the main handler, then `docs/ipc-spec.md`.
- Database changes: add an Alembic migration. Never edit an applied migration.

## 5. Environment variables

| Variable | Effect |
|---|---|
| `OVI_DATA_DIR` | Overrides the data directory (used by tests) |
| `OVI_PYTHON` | Overrides the Python interpreter used to start the engine |

## 6. Offline test on Windows (manual, until Phase 7 automation)

1. Disable all network adapters (Settings → Network → Change adapter options).
2. Run `npm run e2e`.
3. Confirm all tests pass.
4. Re-enable the adapters.
