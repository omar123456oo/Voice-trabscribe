import { z } from 'zod';
import {
  audioCandidateSchema,
  brandingSchema,
  ENGINE_METHOD,
  IPC_CHANNELS,
  MAIN_HANDLED_CHANNELS,
  type MainHandledChannel,
  ipcContract,
  type EngineStatusDto,
  type IpcChannel,
  type IpcResult,
  jobSchema,
  projectSchema,
} from '@ovi/shared-contracts';
import { EngineRpcError } from '../engine/engine-client';
import type { PathTokenStore } from '../path-tokens';
import { isTrustedSender } from '../security';

export interface IpcMainLike {
  handle(channel: string, listener: (event: unknown, payload: unknown) => Promise<unknown>): void;
}

export interface EngineLike {
  status(): EngineStatusDto;
  restart(): Promise<void>;
  client(): { call<T = unknown>(method: string, params?: unknown, opts?: { timeoutMs?: number }): Promise<T> };
}

// models.install hashes and copies a whole model package (up to several GB for large-v3) inside a
// single RPC call. The default 30s call timeout is tuned for ordinary metadata calls and can be
// exceeded by that copy on slow disks; give this one call specifically a lot more room rather than
// raising the default for every other call too (I5 partial fix -- this stays a synchronous call,
// not a background job: see the ledger's fix-wave ruling for why that's deliberately out of scope).
const MODEL_INSTALL_TIMEOUT_MS = 10 * 60 * 1000;

type Logger = (level: 'warn' | 'error', message: string) => void;

/** Main-process services used by the channels the main process handles itself. */
export interface MainDeps {
  pickFiles: () => Promise<string[]>;
  tokens: PathTokenStore;
  /** Save dialog for a backup; null when cancelled. */
  pickBackupDestination?: (defaultName: string) => Promise<string | null>;
  /** Save dialog for a PDF report; null when cancelled. */
  pickReportDestination?: (defaultName: string) => Promise<string | null>;
  /** Open dialog for a backup; null when cancelled. */
  pickBackupFile?: () => Promise<string | null>;
  pickReportLogo?: () => Promise<string | null>;
  /** Directory picker for a local model package; null when cancelled. */
  pickModelPackage?: () => Promise<string | null>;
}

const probeResultSchema = audioCandidateSchema.omit({ token: true });

function fail(code: string, message: string, data?: Record<string, unknown>): IpcResult<never> {
  return { ok: false, error: data ? { code, message, data } : { code, message } };
}

function senderUrl(event: unknown): string | undefined {
  const frame = (event as { senderFrame?: { url?: string } | null })?.senderFrame;
  return frame?.url;
}

/** Register one handler per allowlisted channel. Every request is sender-checked and schema-validated. */
export function registerIpc(
  ipcMain: IpcMainLike,
  engine: EngineLike,
  log: Logger = () => undefined,
  deps?: MainDeps,
): void {
  for (const channel of IPC_CHANNELS) {
    ipcMain.handle(channel, (event, payload) => handle(channel, event, payload, engine, log, deps));
  }
}

/**
 * Build a listener for engine notifications that validates and forwards the ones the renderer
 * may see. Anything else, or anything malformed, is dropped.
 */
export function engineEventForwarder(
  send: (channel: 'jobs:updated', payload: unknown) => void,
  log: Logger,
): (method: string, params: unknown) => void {
  return (method, params) => {
    if (method !== 'job.updated') return;
    const r = jobSchema.safeParse(params);
    if (!r.success) {
      log('warn', `dropped malformed job.updated notification: ${r.error.message}`);
      return;
    }
    send('jobs:updated', r.data);
  };
}

async function callEngine(
  engine: EngineLike,
  channel: string,
  method: string,
  params: unknown,
  schema: z.ZodType,
  log: Logger,
  callOpts?: { timeoutMs?: number },
): Promise<IpcResult<unknown>> {
  if (engine.status().state !== 'ready') {
    return fail('ENGINE_UNAVAILABLE', 'The AI engine is not running');
  }
  try {
    const raw = await engine.client().call(method, params, callOpts);
    const res = schema.safeParse(raw);
    if (!res.success) {
      log('error', `engine returned invalid data for ${channel}: ${res.error.message}`);
      return fail('ENGINE_BAD_RESPONSE', 'The AI engine returned unexpected data');
    }
    return { ok: true, data: res.data };
  } catch (e) {
    if (e instanceof EngineRpcError) return fail(e.appCode, e.message, e.data);
    log('error', `ipc ${channel} failed: ${(e as Error).stack ?? e}`);
    return fail('INTERNAL', 'Unexpected error');
  }
}

async function pickFiles(engine: EngineLike, deps: MainDeps, log: Logger): Promise<IpcResult<unknown>> {
  if (engine.status().state !== 'ready') {
    return fail('ENGINE_UNAVAILABLE', 'The AI engine is not running');
  }
  const paths = await deps.pickFiles();
  const out: unknown[] = [];
  for (const path of paths) {
    const r = await callEngine(engine, 'audio:pick-files', 'audio.probe', { path }, probeResultSchema, log);
    if (!r.ok) return r;
    out.push({ ...(r.data as object), token: deps.tokens.issue(path) });
  }
  return { ok: true, data: out };
}

async function importFiles(
  engine: EngineLike,
  deps: MainDeps,
  req: { projectId: string; tokens: string[] },
  log: Logger,
): Promise<IpcResult<unknown>> {
  const paths = req.tokens.map((t) => deps.tokens.resolve(t)).filter((p): p is string => p !== null);
  if (paths.length === 0) {
    return fail('SELECTION_EXPIRED', 'The selected files are no longer available. Select them again.');
  }
  return callEngine(
    engine,
    'audio:import',
    'audio.import',
    { projectId: req.projectId, paths },
    ipcContract['audio:import'].response,
    log,
  );
}

async function pickModelPackage(engine: EngineLike, deps: MainDeps, log: Logger): Promise<IpcResult<unknown>> {
  if (engine.status().state !== 'ready') {
    return fail('ENGINE_UNAVAILABLE', 'The AI engine is not running');
  }
  try {
    const dir = await deps.pickModelPackage!();
    if (!dir) return { ok: true, data: null };
    return { ok: true, data: { token: deps.tokens.issue(dir) } };
  } catch (e) {
    log('error', `ipc models:pick-package failed: ${(e as Error).stack ?? e}`);
    return fail('INTERNAL', 'Unexpected error');
  }
}

async function installModel(
  engine: EngineLike,
  deps: MainDeps,
  req: { token: string },
  log: Logger,
): Promise<IpcResult<unknown>> {
  const path = deps.tokens.resolve(req.token);
  if (path === null) {
    return fail('SELECTION_EXPIRED', 'The selected folder is no longer available. Select it again.');
  }
  return callEngine(
    engine,
    'models:install',
    'models.install',
    { path },
    ipcContract['models:install'].response,
    log,
    { timeoutMs: MODEL_INSTALL_TIMEOUT_MS },
  );
}

async function handle(
  channel: IpcChannel,
  event: unknown,
  payload: unknown,
  engine: EngineLike,
  log: Logger,
  deps: MainDeps | undefined,
): Promise<IpcResult<unknown>> {
  if (!isTrustedSender(senderUrl(event))) {
    log('warn', `rejected ${channel} from untrusted sender ${senderUrl(event)}`);
    return fail('FORBIDDEN', 'Request rejected');
  }
  const contract = ipcContract[channel];
  const req = contract.request.safeParse(payload ?? {});
  if (!req.success) {
    return fail('INVALID_INPUT', req.error.issues.map((i) => `${i.path.join('.') || 'payload'}: ${i.message}`).join('; '));
  }

  if (channel === 'system:status') {
    if ((req.data as { restart?: boolean }).restart) await engine.restart();
    return { ok: true, data: engine.status() };
  }

  if (channel === 'audio:pick-files' && deps) {
    try {
      return await pickFiles(engine, deps, log);
    } catch (e) {
      log('error', `ipc ${channel} failed: ${(e as Error).stack ?? e}`);
      return fail('INTERNAL', 'Unexpected error');
    }
  }
  if (channel === 'audio:import' && deps) {
    return importFiles(engine, deps, req.data as { projectId: string; tokens: string[] }, log);
  }
  if (channel === 'recording:append') {
    // Audio bytes cannot travel through JSON-RPC as binary: send them base64-encoded.
    const r = req.data as { recordingId: string; seq: number; pcm: Uint8Array };
    const pcm = Buffer.from(r.pcm.buffer, r.pcm.byteOffset, r.pcm.byteLength).toString('base64');
    return callEngine(
      engine,
      channel,
      'recordings.append',
      { recordingId: r.recordingId, seq: r.seq, pcm },
      contract.response,
      log,
    );
  }
  if (channel === 'projects:export' && deps?.pickBackupDestination) {
    const { id } = req.data as { id: string };
    const project = await callEngine(engine, channel, 'projects.get', { id }, projectSchema, log);
    if (!project.ok) return project;
    const dest = await deps.pickBackupDestination((project.data as { name: string }).name);
    if (!dest) return { ok: true, data: null };
    return callEngine(engine, channel, 'projects.export', { projectId: id, destPath: dest }, jobSchema, log);
  }
  if (channel === 'reports:export' && deps?.pickReportDestination) {
    const { recordingId, defaultName, reportType, template, language } = req.data as {
      recordingId: string;
      defaultName: string;
      reportType?: 'A' | 'B' | 'C';
      template?: string;
      language?: 'en' | 'ar';
    };
    if (engine.status().state !== 'ready') return fail('ENGINE_UNAVAILABLE', 'The AI engine is not running');
    const dest = await deps.pickReportDestination(defaultName);
    if (!dest) return { ok: true, data: null };
    const options = {
      ...(reportType ? { reportType } : {}),
      ...(template ? { template } : {}),
      ...(language ? { language } : {}),
    };
    return callEngine(engine, channel, 'reports.export', { recordingId, destPath: dest, ...options }, contract.response, log);
  }
  if (channel === 'projects:restore' && deps?.pickBackupFile) {
    if (engine.status().state !== 'ready') return fail('ENGINE_UNAVAILABLE', 'The AI engine is not running');
    const file = await deps.pickBackupFile();
    if (!file) return { ok: true, data: null };
    return callEngine(engine, channel, 'projects.restore', { archivePath: file }, jobSchema, log);
  }
  if (channel === 'branding:pick-report-logo' && deps?.pickReportLogo) {
    if (engine.status().state !== 'ready') return fail('ENGINE_UNAVAILABLE', 'The AI engine is not running');
    const file = await deps.pickReportLogo();
    if (!file) return { ok: true, data: null };
    return callEngine(engine, channel, 'branding.setReportLogo', { path: file }, brandingSchema, log);
  }
  if (channel === 'models:pick-package' && deps?.pickModelPackage) {
    return pickModelPackage(engine, deps, log);
  }
  if (channel === 'models:install' && deps) {
    return installModel(engine, deps, req.data as { token: string }, log);
  }
  if ((MAIN_HANDLED_CHANNELS as readonly string[]).includes(channel)) {
    return fail('NOT_SUPPORTED', `${channel} is not available yet`);
  }
  const method = ENGINE_METHOD[channel as Exclude<IpcChannel, MainHandledChannel>];
  return callEngine(engine, channel, method, req.data, contract.response, log);
}
