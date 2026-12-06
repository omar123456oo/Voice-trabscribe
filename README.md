# Offline AI Voice Intelligence Desktop

A desktop application that records, imports, transcribes and analyses Arabic, English and mixed Arabic–English voice conversations. All processing runs on the local machine. The application does not need an internet connection, cloud services or online accounts.

> **Status:** Phase 1 (Architecture and Foundation). See [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) for what works today. AI features (transcription, diarization, summaries, reports) are not implemented yet.

## Components

| Component | Location | Technology |
|---|---|---|
| Desktop shell (main + preload) | `apps/desktop/src/main`, `apps/desktop/src/preload` | Electron, TypeScript |
| User interface | `apps/desktop/src/renderer` | Angular, Angular Material |
| Shared IPC contracts | `packages/shared-contracts` | TypeScript, zod |
| AI engine and database | `services/ai-engine` | Python 3.12, SQLAlchemy, Alembic |

## Quick start (development)

Requirements: Node.js 22 or later, [uv](https://docs.astral.sh/uv/). Check them with:

```bash
node scripts/check-env.mjs
```

Install and run:

```bash
npm install
npm run engine:setup     # creates services/ai-engine/.venv
npm run ffmpeg:fetch     # downloads the LGPL FFmpeg build into vendor/ffmpeg (checksum verified)
npm run dev              # builds and starts the desktop app
```

Run the tests:

```bash
npm test                 # contracts, engine and desktop unit tests
npm run e2e              # end-to-end tests (builds required first)
```

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md): components, process model, data flow
- [DATABASE_DESIGN.md](DATABASE_DESIGN.md): tables and relationships
- [SECURITY.md](SECURITY.md): security and offline controls
- [DEVELOPMENT_GUIDE.md](DEVELOPMENT_GUIDE.md): setup, conventions, testing
- [docs/ipc-spec.md](docs/ipc-spec.md): IPC channels and engine methods
- [docs/adr/](docs/adr/): architecture decision records
- [docs/third-party-licences.md](docs/third-party-licences.md): dependency licences

## Documents

1. [README.md](README.md) — overview
2. [INSTALLATION.md](INSTALLATION.md) — install, models, building installers
3. [USER_GUIDE.md](USER_GUIDE.md) — how to use the app
4. [ARCHITECTURE.md](ARCHITECTURE.md) — components and data flow
5. [DATABASE_DESIGN.md](DATABASE_DESIGN.md) — schema
6. [docs/ipc-spec.md](docs/ipc-spec.md) — IPC and engine RPC contract
7. [SECURITY.md](SECURITY.md) — security controls and review
8. [docs/model-package-format.md](docs/model-package-format.md) — offline model packages
9. [docs/third-party-licences.md](docs/third-party-licences.md) — licences
10. [DEVELOPMENT_GUIDE.md](DEVELOPMENT_GUIDE.md) — developer setup and tests
11. [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) — status, limitations, test results
12. [docs/offline-verification.md](docs/offline-verification.md) — offline acceptance checklist
