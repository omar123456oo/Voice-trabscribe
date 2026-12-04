import {
  ENGINE_METHOD,
  IPC_CHANNELS,
  MAIN_HANDLED_CHANNELS,
  type MainHandledChannel,
  ipcContract,
  type EngineStatusDto,
  type IpcChannel,
  type IpcResult,
} from '@ovi/shared-contracts';
import { EngineRpcError } from '../engine/engine-client';
import { isTrustedSender } from '../security';

export interface IpcMainLike {
  handle(channel: string, listener: (event: unknown, payload: unknown) => Promise<unknown>): void;
}

export interface EngineLike {
  status(): EngineStatusDto;
  restart(): Promise<void>;
  client(): { call<T = unknown>(method: string, params?: unknown): Promise<T> };
}

type Logger = (level: 'warn' | 'error', message: string) => void;

function fail(code: string, message: string): IpcResult<never> {
  return { ok: false, error: { code, message } };
}

function senderUrl(event: unknown): string | undefined {
  const frame = (event as { senderFrame?: { url?: string } | null })?.senderFrame;
  return frame?.url;
}

/** Register one handler per allowlisted channel. Every request is sender-checked and schema-validated. */
export function registerIpc(ipcMain: IpcMainLike, engine: EngineLike, log: Logger = () => undefined): void {
  for (const channel of IPC_CHANNELS) {
    ipcMain.handle(channel, (event, payload) => handle(channel, event, payload, engine, log));
  }
}

async function handle(
  channel: IpcChannel,
  event: unknown,
  payload: unknown,
  engine: EngineLike,
  log: Logger,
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

  if ((MAIN_HANDLED_CHANNELS as readonly string[]).includes(channel)) {
    return fail('NOT_SUPPORTED', `${channel} is not available yet`);
  }
  const method = ENGINE_METHOD[channel as Exclude<IpcChannel, MainHandledChannel>];

  if (engine.status().state !== 'ready') {
    return fail('ENGINE_UNAVAILABLE', 'The AI engine is not running');
  }

  try {
    const raw = await engine.client().call(method, req.data);
    const res = contract.response.safeParse(raw);
    if (!res.success) {
      log('error', `engine returned invalid data for ${channel}: ${res.error.message}`);
      return fail('ENGINE_BAD_RESPONSE', 'The AI engine returned unexpected data');
    }
    return { ok: true, data: res.data };
  } catch (e) {
    if (e instanceof EngineRpcError) return fail(e.appCode, e.message);
    log('error', `ipc ${channel} failed: ${(e as Error).stack ?? e}`);
    return fail('INTERNAL', 'Unexpected error');
  }
}
