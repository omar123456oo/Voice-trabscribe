import { describe, expect, it } from 'vitest';
import type { EngineStatusDto } from '@ovi/shared-contracts';
import { registerIpc, type EngineLike, type IpcMainLike } from '../src/main/ipc/register-ipc';
import { EngineRpcError } from '../src/main/engine/engine-client';

type Handler = (event: unknown, payload: unknown) => Promise<unknown>;

const goodEvent = { senderFrame: { url: 'app://ovi/index.html' } };
const project = {
  id: '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11',
  name: 'مشروع تجريبي – Test 1',
  description: null,
  status: 'active',
  createdAt: '2026-12-04T00:00:00Z',
  updatedAt: '2026-12-04T00:00:00Z',
};

function setup(callImpl: (m: string, p: unknown) => Promise<unknown> = async () => project, state: EngineStatusDto['state'] = 'ready') {
  const handlers = new Map<string, Handler>();
  const ipcMain: IpcMainLike = { handle: (c, fn) => void handlers.set(c, fn as Handler) };
  const calls: [string, unknown][] = [];
  let restarted = 0;
  const status: EngineStatusDto = { state };
  const engine: EngineLike = {
    status: () => status,
    restart: async () => void restarted++,
    client: () => ({ call: async (m: string, p?: unknown) => (calls.push([m, p]), callImpl(m, p)) }) as never,
  };
  registerIpc(ipcMain, engine);
  return { handlers, calls, restarts: () => restarted };
}

describe('registerIpc', () => {
  it('registers exactly the allowlisted channels', () => {
    const { handlers } = setup();
    expect([...handlers.keys()].sort()).toEqual(
      ['dashboard:stats', 'projects:create', 'projects:list', 'settings:get', 'settings:set', 'system:info', 'system:status'].sort(),
    );
  });

  it('ipc rejects invalid payload without calling engine', async () => {
    const { handlers, calls } = setup();
    const r = await handlers.get('projects:create')!(goodEvent, { name: '' });
    expect(r).toMatchObject({ ok: false, error: { code: 'INVALID_INPUT' } });
    expect(calls).toEqual([]);
  });

  it('ipc rejects sender outside app://', async () => {
    const { handlers, calls } = setup();
    const r = await handlers.get('projects:create')!({ senderFrame: { url: 'https://evil.example/' } }, { name: 'x' });
    expect(r).toMatchObject({ ok: false, error: { code: 'FORBIDDEN' } });
    const r2 = await handlers.get('projects:create')!({ senderFrame: null }, { name: 'x' });
    expect(r2).toMatchObject({ ok: false, error: { code: 'FORBIDDEN' } });
    expect(calls).toEqual([]);
  });

  it('forwards valid request to engine method and returns data', async () => {
    const { handlers, calls } = setup();
    const r = await handlers.get('projects:create')!(goodEvent, { name: '  مشروع تجريبي – Test 1 ' });
    expect(r).toEqual({ ok: true, data: project });
    expect(calls).toEqual([['projects.create', { name: 'مشروع تجريبي – Test 1' }]]);
  });

  it('rejects malformed engine response', async () => {
    const { handlers } = setup(async () => ({ id: 'not-a-uuid' }));
    const r = await handlers.get('projects:create')!(goodEvent, { name: 'x' });
    expect(r).toMatchObject({ ok: false, error: { code: 'ENGINE_BAD_RESPONSE' } });
  });

  it('maps engine errors to error result', async () => {
    const { handlers } = setup(async () => {
      throw new EngineRpcError(-32602, 'name is required');
    });
    const r = await handlers.get('projects:create')!(goodEvent, { name: 'x' });
    expect(r).toEqual({ ok: false, error: { code: 'INVALID_INPUT', message: 'name is required' } });
  });

  it('hides unexpected errors', async () => {
    const { handlers } = setup(async () => {
      throw new Error('stack secrets');
    });
    const r = (await handlers.get('dashboard:stats')!(goodEvent, {})) as { ok: false; error: { message: string } };
    expect(r.ok).toBe(false);
    expect(r.error.message).not.toContain('secrets');
  });

  it('system:status answers from main and restart flag restarts engine', async () => {
    const { handlers, calls, restarts } = setup();
    expect(await handlers.get('system:status')!(goodEvent, {})).toEqual({ ok: true, data: { state: 'ready' } });
    await handlers.get('system:status')!(goodEvent, { restart: true });
    expect(restarts()).toBe(1);
    expect(calls).toEqual([]);
  });

  it('returns ENGINE_UNAVAILABLE when engine is not ready', async () => {
    const { handlers, calls } = setup(undefined, 'error');
    const r = await handlers.get('dashboard:stats')!(goodEvent, {});
    expect(r).toMatchObject({ ok: false, error: { code: 'ENGINE_UNAVAILABLE' } });
    expect(calls).toEqual([]);
  });
});
