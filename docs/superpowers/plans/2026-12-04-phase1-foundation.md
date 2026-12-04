# Phase 1 — Architecture and Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A running offline desktop app: Electron shell + Angular UI + Python engine over stdio JSON-RPC + SQLite with the full schema, secure IPC, logging, and a dashboard showing real data.

**Architecture:** Electron main spawns the Python engine and talks JSON-RPC 2.0 over stdin/stdout. The engine is the single SQLite writer (SQLAlchemy 2 + Alembic). The sandboxed renderer reaches main only through `window.ovi.invoke`, and main validates channel + payload with zod schemas from `packages/shared-contracts`. See roadmap §2 for the decisions.

**Tech Stack:** Electron (latest stable), TypeScript 5.x, esbuild (main + preload bundles), Angular 20 + Angular Material, RxJS/signals, zod, vitest, Playwright (`_electron`), Python 3.12 via `uv`, SQLAlchemy 2, Alembic, pytest, electron-log.

**Spec:** `docs/spec/master-requirements.md` §3, §4, §5 Module 1, §6, §9, §12 Phase 1, §13, §15, §16. Roadmap: `docs/superpowers/plans/2026-12-04-roadmap.md`.

## Global Constraints

- `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`; explicit IPC channel allowlist; strict IPC validation.
- No network listener in any process. No telemetry. No runtime downloads.
- Never hardcode machine-specific paths: data dir = `app.getPath('userData')` unless `OVI_DATA_DIR` env var is set; engine receives it as `--data-dir`.
- UUID (v4, string) primary keys on every table. Foreign keys ON. Indexes on every FK column.
- Audio never stored as BLOBs; DB stores paths relative to data dir.
- No mock/sample data in production code paths. Unbuilt screens show an honest "Planned for Phase N" empty state.
- Arabic and English everywhere: UTF-8 end to end, RTL layout when UI language is Arabic.
- Never commit models, recordings, `*.db`, `.venv`, `node_modules`, `dist`.
- Python stdout is reserved for JSON-RPC frames; all logs go to stderr and to the log file.
- **Target OS is Windows; development happens on Linux.** All code must be cross-platform: `path.join`/`pathlib` only, no bash in runtime code, no POSIX signals for engine shutdown, UTF-8 forced on stdio, CRLF-safe parsing. Dev scripts are Node `.mjs`, not shell.
- Commercial distribution: add only dependencies whose licence allows commercial redistribution (record each in `docs/third-party-licences.md`).

## Review Focus

1. **Engine missing or crashing at launch** (no `.venv`, import error, exit mid-session): UI must show an "AI engine unavailable" error state with a Retry button, never a blank or frozen window. Test in Task 5 + Task 8.
2. **Stray `print()` from a library corrupting the stdio protocol:** engine must redirect `sys.stdout` to stderr after capturing the real stdout handle. Test in Task 3.
3. **Arabic / mixed text round trip** (project name `مشروع تجريبي – Test 1`) through renderer → IPC → engine → SQLite → back, byte-identical. Tests in Task 4 + Task 8.
4. **Paths with spaces and non-ASCII** (this repo lives in `Voice application`): data dir and engine path handling. Test in Task 4 (`tmp_path / "dir with space/بيانات"`) and Task 5.
5. **Upgrade on an existing database:** `alembic upgrade head` at every engine start must be idempotent and keep data. Test in Task 4.

---

## File Structure

```
package.json                      npm workspaces root, scripts: dev, build, test, e2e
tsconfig.base.json
.gitignore  .editorconfig
scripts/check-env.mjs             prints tool versions, exits 1 on missing hard requirement (cross-platform)
packages/shared-contracts/
  src/channels.ts                 IPC channel allowlist + per-channel zod request/response schemas
  src/models.ts                   DTO types (ProjectDto, DashboardStatsDto, EngineStatusDto, SystemInfoDto)
  src/index.ts
  test/channels.test.ts
services/ai-engine/
  pyproject.toml  uv.lock  alembic.ini
  app/main.py                     entrypoint: parse --data-dir, set up logging, run server
  app/api/rpc.py                  JSON-RPC framing, dispatch, error mapping
  app/api/methods.py              method registry: system.*, projects.*, dashboard.*
  app/core/logging.py  app/core/paths.py  app/core/errors.py
  app/system/hardware.py          CPU/RAM/disk/GPU detection
  app/database/engine.py          create_engine, pragmas, session_scope()
  app/database/models.py          all 13 entities
  app/database/migrations/        alembic env + versions/0001_initial.py
  app/database/repositories/projects.py
  app/database/repositories/dashboard.py
  tests/...
apps/desktop/
  package.json  angular.json  tsconfig*.json  esbuild.config.mjs
  src/main/main.ts                app lifecycle, window, protocol, security
  src/main/security.ts            CSP, network block, navigation/permission guards
  src/main/engine/engine-process.ts   spawn/restart/stop Python
  src/main/engine/engine-client.ts    JSON-RPC client over child stdio
  src/main/ipc/register-ipc.ts    allowlisted handlers → engine
  src/main/logging.ts
  src/preload/preload.ts
  src/renderer/                   Angular app (sourceRoot)
    app/core/  app/shared/  app/modules/{dashboard,projects,audio,transcription,speakers,topics,reports,settings}/
  test/                           vitest for main
  e2e/                            Playwright Electron tests
docs/  README.md  ARCHITECTURE.md  DATABASE_DESIGN.md  DEVELOPMENT_GUIDE.md  SECURITY.md  DEVELOPMENT_STATUS.md
docs/adr/0001-stdio-jsonrpc.md  0002-engine-owns-database.md  0003-offline-enforcement.md
docs/ipc-spec.md
```

---

### Task 0: Unblock the environment (owner action, needs sudo)

- [ ] Install Python tooling and FFmpeg: `sudo apt install python3-venv python3-pip ffmpeg` and `curl -LsSf https://astral.sh/uv/install.sh | sh` (uv is the project's Python manager).
- [ ] Verify: `uv --version`, `ffmpeg -version`, `python3 -m venv /tmp/x` all succeed.
- [ ] Optional (GPU later): proprietary NVIDIA driver; not needed for Phase 1.

### Task 1: Repository bootstrap and documentation skeleton

**Files:** Create root `package.json`, `tsconfig.base.json`, `.gitignore`, `.editorconfig`, `.gitattributes` (`* text=auto eol=lf`), `scripts/check-env.mjs`, `docs/third-party-licences.md`, `README.md`, `ARCHITECTURE.md`, `DATABASE_DESIGN.md`, `DEVELOPMENT_GUIDE.md`, `SECURITY.md`, `DEVELOPMENT_STATUS.md`, `docs/adr/0001..0003`, `docs/ipc-spec.md`.

**Interfaces:** Produces npm workspaces `packages/*`, `apps/*`; root scripts `test` (runs all workspace tests + `uv run pytest`), `dev`, `build`, `e2e`.

- [ ] `git init`; `.gitignore` covers `node_modules/ dist/ out/ .venv/ __pycache__/ *.db *.db-* models/** !models/.gitkeep storage/** !storage/.gitkeep *.wav *.mp3 *.m4a *.flac`.
- [ ] `scripts/check-env.mjs` prints node, npm, python, uv, ffmpeg, GPU and exits 1 when node, uv or Python 3.12 is missing. Works on Linux and Windows. Run `node scripts/check-env.mjs`: exits 0 after Task 0.
- [ ] Docs: ARCHITECTURE.md (component diagram, process model, data flow), DATABASE_DESIGN.md (ER description of all 13 entities from Task 4), SECURITY.md (the Global Constraints security rules + threat notes), ADRs from roadmap §2, DEVELOPMENT_STATUS.md with the spec §16 headings.
- [ ] Commit `chore: bootstrap repository and documentation skeleton`.

### Task 2: Shared IPC contracts

**Files:** `packages/shared-contracts/{package.json,src/channels.ts,src/models.ts,src/index.ts,test/channels.test.ts}`

**Interfaces — Produces:**
```ts
export const IPC_CHANNELS = ['system:status','system:info','projects:create','projects:list','dashboard:stats','settings:get','settings:set'] as const;
export type IpcChannel = typeof IPC_CHANNELS[number];
export const ipcContract: { [C in IpcChannel]: { request: z.ZodType; response: z.ZodType } };
export const IPC_EVENTS = ['engine:status-changed'] as const;
export function isIpcChannel(x: unknown): x is IpcChannel;
// models.ts
type EngineState = 'starting'|'ready'|'error'|'stopped';
interface EngineStatusDto { state: EngineState; message?: string; engineVersion?: string; schemaRevision?: string }
interface ProjectDto { id: string; name: string; description: string|null; status: 'active'|'archived'; createdAt: string; updatedAt: string }
interface DashboardStatsDto { totalProjects: number; totalRecordings: number; processedRecordings: number;
  jobs: { queued: number; running: number; failed: number; completed: number };
  storage: { dataDirBytes: number; diskFreeBytes: number; diskTotalBytes: number };
  models: { installed: number; verified: number }; recentProjects: ProjectDto[] }
interface SystemInfoDto { os: string; cpuModel: string; cpuThreads: number; ramTotalBytes: number; ramAvailableBytes: number;
  gpus: { name: string; vendor: string; usable: boolean; reason?: string }[]; pythonVersion: string }
```
`projects:create` request: `{ name: string (trimmed, 1..200 chars), description?: string (≤2000) }`. Settings keys limited to an enum: `ui.language` (`'en'|'ar'`), `ui.theme` (`'light'|'dark'|'system'`).

- [ ] Tests: `rejects unknown channel`, `projects:create rejects empty and 201-char name`, `projects:create accepts Arabic name 'مشروع تجريبي – Test 1' unchanged`, `settings:set rejects unknown key`, `dashboard:stats response rejects negative counts`.
- [ ] Run `npm test -w packages/shared-contracts` → FAIL, implement, → PASS. Commit.

### Task 3: Python engine skeleton and JSON-RPC server

**Files:** `services/ai-engine/{pyproject.toml,app/main.py,app/api/rpc.py,app/api/methods.py,app/core/*.py,app/system/hardware.py}`, `tests/test_rpc.py`, `tests/test_hardware.py`.

**Interfaces — Produces:**
- CLI: `python -m app.main --data-dir <path> [--log-level INFO]`. On ready, writes notification `{"jsonrpc":"2.0","method":"engine.ready","params":{"engineVersion":..,"schemaRevision":..}}`.
- Framing: one JSON object per line, UTF-8, `ensure_ascii=False`.
- `class RpcServer: register(name: str, fn: Callable[[dict], Any]); serve(stdin: TextIO, stdout: TextIO) -> None`
- Error codes: `-32700` parse, `-32601` method not found, `-32602` invalid params (raised as `InvalidParams`), `-32000` app error (`EngineError(code_str, message)` → `data.code`).
- Methods: `system.ping -> {"pong": true}`, `system.info -> SystemInfoDto` shape (snake→camel done in engine; responses are camelCase), `system.shutdown -> {"ok": true}` then clean exit (closes DB). EOF on stdin also triggers clean exit.
- stdio: `sys.stdin.reconfigure(encoding='utf-8')`; real stdout re-opened UTF-8 with `newline='\n'` (Windows would otherwise write CRLF).
- `hardware.detect_gpus() -> list[dict]`: Windows → PowerShell `Get-CimInstance Win32_VideoController`; Linux → `lspci`. Mark NVIDIA `usable=False, reason="nvidia driver not loaded"` when `nvidia-smi` is absent. Tool missing or failing → empty list, no exception.

- [ ] Tests: `test_ping_roundtrip`, `test_unknown_method_returns_32601`, `test_malformed_line_returns_32700_and_server_continues`, `test_invalid_params_returns_32602`, `test_print_in_handler_does_not_corrupt_stdout` (handler calls `print("noise")`; stdout contains only valid JSON lines), `test_arabic_payload_roundtrip_not_escaped`, `test_detect_gpus_without_lspci_returns_empty` (monkeypatch `shutil.which`), `test_detect_gpus_parses_windows_cim_output` (monkeypatch `sys.platform` + subprocess output), `test_stdin_eof_exits_cleanly`, `test_crlf_input_line_parses`.
- [ ] `uv run pytest` FAIL → implement → PASS. `uv run ruff check` clean. Commit.

### Task 4: Database schema, migrations, repositories

**Files:** `app/database/{engine.py,models.py,migrations/env.py,migrations/versions/0001_initial.py}`, `app/database/repositories/{projects.py,dashboard.py}`, register `projects.create`, `projects.list`, `dashboard.stats`, `settings.get`, `settings.set` in `methods.py`; tests `tests/test_migrations.py`, `tests/test_projects_repo.py`, `tests/test_dashboard_repo.py`.

**Interfaces — Produces:**
- `init_database(data_dir: Path) -> Engine` — creates `<data_dir>/database/ovi.db`, sets `PRAGMA foreign_keys=ON`, `journal_mode=WAL`, `busy_timeout=5000` on every connection, runs `alembic upgrade head`.
- `session_scope(engine) -> ContextManager[Session]` — commit on success, rollback on exception.
- `ProjectsRepo.create(name, description) -> Project`, `.list(limit=50, include_archived=False) -> list[Project]` ordered by `updated_at desc`.
- `dashboard_stats(session, data_dir) -> dict` matching `DashboardStatsDto`.

**Schema (all PK `id TEXT` uuid4; timestamps ISO-8601 UTC TEXT; FK `ON DELETE CASCADE` unless noted):**

| Table | Key columns |
|---|---|
| projects | name, description, status(active/archived), created_at, updated_at |
| recordings | project_id→projects, source(import/live), original_path, enhanced_path NULL, file_name, format, codec, duration_ms, sample_rate, channels, size_bytes, sha256, status, created_at |
| processing_jobs | project_id, recording_id NULL, job_type, status(queued/running/completed/failed/cancelled), progress REAL, stage, checkpoint_json, error_message, params_json, created_at, started_at, finished_at |
| speakers | recording_id, label, display_name, color, is_merged_into→speakers NULL (SET NULL) |
| transcript_segments | recording_id, speaker_id NULL (SET NULL), seq, start_ms, end_ms, original_text, edited_text NULL, language, confidence NULL, is_overlap, speaker_confidence NULL, is_user_modified, updated_at |
| speaker_role_assignments | speaker_id, role(pilot/gci/unknown/other), custom_role, source(ai/user/mapping), confidence NULL, evidence_json, is_confirmed, created_at |
| topics | recording_id, title_original, title_edited NULL, display_order, start_ms, end_ms |
| topic_segments | topic_id, segment_id; PK(topic_id, segment_id) |
| topic_summaries | topic_id, language, version, content_json (summary, points, instructions, decisions, unresolved, citations: segment ids), is_ai_generated, model_id NULL, created_at |
| generated_reports | project_id, report_type(A/B/C), template, file_path, created_at |
| app_settings | key PK TEXT, value_json, updated_at |
| model_registry | kind(asr/vad/denoise/diarization/llm/embedding), name, version, path, sha256, size_bytes, licence, status(installed/verified/invalid), installed_at |
| processing_logs | job_id NULL, project_id NULL, level, message, context_json, created_at |

Indexes: every FK column; `transcript_segments(recording_id, start_ms)`; `processing_jobs(status)`; `projects(updated_at)`.

- [ ] Tests: `test_upgrade_creates_all_13_tables`, `test_upgrade_twice_is_idempotent_and_keeps_rows`, `test_foreign_keys_enforced` (insert recording with unknown project_id → IntegrityError), `test_create_and_list_arabic_name_roundtrip`, `test_data_dir_with_space_and_arabic` (`tmp_path/"dir with space"/"بيانات"`), `test_session_scope_rolls_back_on_error`, `test_dashboard_stats_empty_db_all_zero`, `test_dashboard_stats_counts_jobs_by_status`.
- [ ] FAIL → implement → PASS. Write DATABASE_DESIGN.md from the table above. Commit.

### Task 5: Electron main — engine process, RPC client, IPC, security, logging

**Files:** `apps/desktop/src/main/*`, `apps/desktop/esbuild.config.mjs`, `apps/desktop/test/{engine-client.test.ts,ipc.test.ts,security.test.ts}`, test fixture `apps/desktop/test/fixtures/fake_engine.py` (test double: echoes, can crash on command).

**Interfaces — Produces:**
```ts
class EngineClient { constructor(child: ChildProcessWithoutNullStreams, opts?: { timeoutMs?: number /*default 30000*/ });
  call<T>(method: string, params?: unknown): Promise<T>;  onNotification(cb: (method: string, params: unknown) => void): void;
  dispose(reason: string): void /* rejects all pending */ }
class EngineProcess extends EventEmitter /* 'status' → EngineStatusDto */ {
  constructor(opts: { pythonPath: string; engineDir: string; dataDir: string; logDir: string });
  start(): Promise<void>; stop(): Promise<void> /* RPC system.shutdown, close stdin, child.kill() after 5s */; restart(): Promise<void>;
  status(): EngineStatusDto; client(): EngineClient }
function registerIpc(ipcMain: IpcMain, engine: EngineProcess): void
function applySecurity(session: Session, win: BrowserWindow): void
function resolveEnginePaths(isPackaged: boolean, env: NodeJS.ProcessEnv): { pythonPath: string; engineDir: string } // env.OVI_PYTHON overrides; dev default: services/ai-engine/.venv/bin/python (Linux) or .venv\Scripts\python.exe (Windows)
```
- Engine env: `PYTHONUNBUFFERED=1`, `PYTHONIOENCODING=utf-8`, `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`.
- Auto-restart on unexpected exit: max 3 attempts in 60 s, backoff 1 s/2 s/4 s, then state `error`. Renderer may request restart via `system:status` with `{ restart: true }`.
- IPC handler: reject when sender frame URL is not `app://ovi/`; reject unknown channel; zod-parse request (error → `{ ok:false, error:{ code:'INVALID_INPUT', message } }`); forward to engine; zod-parse response. Every handler returns `{ ok: true, data } | { ok: false, error: { code: string, message: string } }`.
- Security: CSP `default-src 'self' app:; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob: app:; connect-src 'self' app:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'`. `webRequest.onBeforeRequest` cancels schemes outside the roadmap §2.4 list. `will-navigate`, `setWindowOpenHandler` → deny. `setPermissionRequestHandler` → allow only `media` (microphone, needed Phase 2), deny rest. `app.on('web-contents-created')` disables `webview`.
- Logging: electron-log to `<userData>/logs/main.log`; engine stderr piped into `<userData>/logs/engine.log`, rotated at 10 MB × 5.

- [ ] Tests: `resolveEnginePaths returns Scripts\\python.exe on win32`, `stop() kills child that ignores shutdown after 5s`, `call resolves matching id`, `call rejects on timeout`, `pending calls reject when engine exits`, `non-JSON stdout line is logged and ignored`, `restart gives up after 3 crashes in 60s and reports error`, `ipc rejects unknown channel`, `ipc rejects invalid payload without calling engine`, `ipc rejects sender outside app://`, `network filter blocks https:// and allows app://`.
- [ ] FAIL → implement → PASS (`npm test -w apps/desktop`). Commit.

### Task 6: Preload bridge

**Files:** `apps/desktop/src/preload/preload.ts`, `apps/desktop/src/renderer/app/core/ovi-api.d.ts`.

**Interfaces — Produces:** `window.ovi: { invoke<C extends IpcChannel>(channel: C, payload: Req<C>): Promise<IpcResult<Res<C>>>; on(event: IpcEvent, cb: (p: unknown) => void): () => void /* unsubscribe */ ; platform: string }`. Bundled by esbuild to one CJS file (sandboxed preloads cannot `require` local modules). Preload checks `isIpcChannel` before sending.

- [ ] Covered by Task 8 E2E `window.ovi exposes only invoke/on/platform` and `window.require is undefined`. Commit.

### Task 7: Angular shell, i18n/RTL, dashboard, create project

**Files:** Angular project with `sourceRoot: src/renderer`; `app/core/{ipc.service.ts,engine-status.service.ts,i18n/translation.service.ts,i18n/en.json,i18n/ar.json,error-handler.ts,notification.service.ts}`, `app/shared/{empty-state,error-state,loading-state,page-header}/`, `app/modules/dashboard/`, `app/modules/projects/create-project-dialog/`, placeholder route components for the other nav entries, `app/app.routes.ts`, `styles/` (Material theme, tokens).

**Interfaces — Produces:**
- `IpcService.invoke<C>(channel, payload): Promise<Res<C>>` — throws `IpcError(code, message)` on `{ok:false}`.
- `EngineStatusService.status: Signal<EngineStatusDto>`; `restart(): Promise<void>`.
- `TranslationService.lang: Signal<'en'|'ar'>`; `t(key: string, params?: Record<string,string|number>): string`; `setLang(l)` persists via `settings:set` and sets `<html dir lang>`.
- Navigation (spec §5 Module 1 order): Dashboard, New Recording, Import Audio, Projects, Transcription, Speaker Management, Topic Analysis, Reports, Settings. Non-Phase-1 routes render `EmptyState` with "Planned for Phase N".
- Dashboard cards: Total projects, Processed recordings, Processing tasks (queued+running), Failed, Completed, Storage (data dir size / free disk), AI models (installed/verified — "No models installed" with link to Settings when 0), Engine status (with Retry when `error`), Recent projects list (empty state with "Create project" CTA). Values come only from `dashboard:stats`; refresh on route enter and after project creation.
- Design: Material 3, neutral slate palette with one accent, Inter / Noto Sans Arabic bundled locally (no Google Fonts CDN), collapsible side nav.

- [ ] Tests (Angular unit, vitest builder `@angular/build:unit-test`; fallback Karma+ChromeHeadless if the builder is unusable): `dashboard shows zeros and empty-state on empty stats`, `dashboard shows error-state with retry when engine state is error`, `create dialog disables submit for blank name`, `translation switch sets html dir=rtl for ar`, `missing translation key returns key and logs warning`.
- [ ] FAIL → implement → PASS. `ng build` succeeds with no warnings about external URLs. Commit.

### Task 8: End-to-end acceptance and status report

**Files:** `apps/desktop/e2e/{launch.spec.ts,security.spec.ts,persistence.spec.ts}`, `playwright.config.ts`; update `DEVELOPMENT_STATUS.md`, `README.md` (run instructions).

Each test launches the built app with `OVI_DATA_DIR` = fresh temp dir.

- [ ] `launch.spec`: window opens; engine status becomes `ready` within 20 s; dashboard shows `0` projects.
- [ ] `launch.spec`: create project `مشروع تجريبي – Test 1` → recent list shows exact string; total projects = 1.
- [ ] `persistence.spec`: close app, relaunch same data dir → project still listed.
- [ ] `persistence.spec`: launch with `OVI_PYTHON=/nonexistent` → dashboard shows engine error state and Retry, no crash.
- [ ] `security.spec`: `window.require`, `window.process` undefined; `window.ovi` keys are exactly `invoke,on,platform`; `fetch('https://example.com')` from renderer rejects; `window.ovi.invoke('fs:read', {})` returns `{ok:false}`.
- [ ] Offline run: execute the e2e suite with networking disabled. Linux dev: `scripts/e2e-offline.mjs` (runs Playwright under `unshare -rn`). Windows: documented manual procedure in DEVELOPMENT_GUIDE.md (disable adapter, run `npm run e2e`); automated Windows run is Phase 7. All pass.
- [ ] Update DEVELOPMENT_STATUS.md with actual results (command output summary, failures if any). Commit `test: phase 1 acceptance`.

## Phase 1 acceptance criteria

All unit suites (contracts, engine, main, renderer) and Task 8 E2E pass, online and offline, on Linux. `check-env.mjs` passes. Windows verification of Phase 1 happens when a Windows machine is available (roadmap §6 Q2). Docs listed in Task 1 exist and match what was built. DEVELOPMENT_STATUS.md records results honestly.
