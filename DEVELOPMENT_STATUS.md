# Development Status

**Current phase:** Phase 1 — Architecture and Foundation: **implemented and tested on Linux**. Final whole-branch review pending.
**Next phase:** Phase 2 — Audio management (needs FFmpeg installed).
**Last updated:** 2026-12-04

## Completed features (Phase 1)

| Area | What works |
|---|---|
| Repository | npm workspaces monorepo, `uv`-managed Python engine, cross-platform environment check (`node scripts/check-env.mjs`) |
| Desktop shell | Electron 45 main process, `app://` protocol with strict CSP, network blocking for non-local schemes, navigation / window-open / webview / permission guards, single-instance lock, logs in `<dataDir>/logs` |
| Secure IPC | Sandboxed preload exposing only `window.ovi.invoke/on/platform`; channel allowlist; sender origin check; zod validation of every request and every engine response |
| AI engine | Python 3.12 JSON-RPC 2.0 server over stdio, stdout protection against stray prints (including native code), hardware detection (CPU, RAM, disk, GPU on Linux and Windows) |
| Engine supervision | Start, ready detection, automatic restart (3 attempts in 60 s with 1/2/4 s backoff), startup timeout, graceful RPC shutdown with kill fallback, manual Retry from the UI |
| Database | SQLite with all 13 entities, UUID keys, foreign keys, indexes, WAL; Alembic migration `0001` runs at every start (idempotent) |
| User interface | Angular 20 (zoneless) shell with 9-item navigation, live engine-status indicator, Arabic/English switch with right-to-left layout, saved language preference |
| Dashboard | Real counts for projects, recordings, jobs (in progress / failed / completed), storage used and free, AI model availability, computer hardware, recent projects; error state with Retry when the engine is down |
| Projects | Create project (Arabic and English names), list recent projects |
| Planned screens | Screens for later phases show an honest "planned for Phase N" state. No sample data. |

## In-progress features

- Final whole-branch review of Phase 1.

## Pending features

- Phase 2: audio import and validation (FFmpeg), live recording, playback, job manager, full project management (rename, archive, delete, backup, restore).
- Phases 3–7: see `docs/superpowers/plans/2026-12-04-roadmap.md`.

## Known limitations

- FFmpeg is not installed on the development machine. Install it with `sudo apt install ffmpeg` before Phase 2.
- The NVIDIA GPU uses the nouveau driver, so CUDA is unavailable. The app runs in CPU mode.
- Windows is the production target, but Phase 1 has been tested on Linux only. Windows tests need a Windows machine (roadmap §6, question 2).
- The `@angular/build:unit-test` builder used for renderer tests is marked experimental by Angular.
- No owner-supplied recordings exist, so domain accuracy cannot be measured in later phases.
- Pilot/GCI classification rules are not yet defined by the owner.
- Installer packaging is Phase 7. The app runs from source with `npm run dev`.

## Test results (2026-12-04, Linux, Zorin OS 18.1)

| Suite | Command | Result |
|---|---|---|
| Shared contracts | `npm run test:contracts` | 12 passed |
| AI engine (pytest) | `npm run test:engine` | 46 passed |
| Electron main (vitest) | `npm run test:main -w apps/desktop` | 36 passed |
| Renderer (Angular + vitest) | `npm run test:renderer -w apps/desktop` | 11 passed |
| End-to-end, online | `npm run e2e` | 11 passed |
| End-to-end, **offline** (no network namespace) | `node scripts/e2e-offline.mjs` | 11 passed |
| Lint / type-check | `uv run ruff check .`, `npx tsc -p apps/desktop/tsconfig.main.json`, `ng build` (strict templates) | clean |

The offline run executes inside a Linux network namespace that has only a loopback interface. DNS and HTTPS requests fail inside it (checked with `curl`).

## Next development actions

1. Complete the final review of Phase 1 and fix any important findings.
2. Install FFmpeg on the development machine.
3. Write the detailed Phase 2 plan (audio management).
