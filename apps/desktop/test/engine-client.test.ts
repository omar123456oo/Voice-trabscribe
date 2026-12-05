import { PassThrough } from 'node:stream';
import { afterEach, describe, expect, it } from 'vitest';
import { EngineClient, EngineRpcError } from '../src/main/engine/engine-client';
import { spawnFake, waitFor } from './helpers';

async function rejection(p: Promise<unknown>): Promise<EngineRpcError> {
  return p.then(
    () => {
      throw new Error('expected rejection');
    },
    (e: EngineRpcError) => e,
  );
}

const clients: EngineClient[] = [];
function track(c: EngineClient) {
  clients.push(c);
  return c;
}
afterEach(() => {
  for (const c of clients.splice(0)) c.dispose('test end');
});

describe('EngineClient', () => {
  it('call resolves matching id', async () => {
    const child = spawnFake();
    const client = track(new EngineClient(child));
    const [a, b] = await Promise.all([client.call('one', { n: 1 }), client.call('two', { n: 'مرحبا' })]);
    expect(a).toEqual({ method: 'one', params: { n: 1 } });
    expect(b).toEqual({ method: 'two', params: { n: 'مرحبا' } });
    child.kill();
  });

  it('delivers notifications', async () => {
    const child = spawnFake();
    const seen: string[] = [];
    const client = track(new EngineClient(child));
    client.onNotification((m) => seen.push(m));
    await waitFor(() => seen.includes('engine.ready'));
    child.kill();
  });

  it('maps JSON-RPC errors to EngineRpcError with app code', async () => {
    const child = spawnFake();
    const client = track(new EngineClient(child));
    const err = await rejection(client.call('fail'));
    expect(err).toBeInstanceOf(EngineRpcError);
    expect(err.rpcCode).toBe(-32000);
    expect(err.appCode).toBe('NOT_FOUND');
    child.kill();
  });

  it('carries the inner error.data payload through as EngineRpcError.data', async () => {
    const stdout = new PassThrough();
    const child = {
      stdin: { write: (_d: string, _e: string, cb: (err?: Error) => void) => cb(), on: () => undefined },
      stdout,
      once: () => undefined,
    } as unknown as ConstructorParameters<typeof EngineClient>[0];
    const client = track(new EngineClient(child));
    const pending = rejection(client.call('transcription.start'));
    stdout.write(
      `${JSON.stringify({
        jsonrpc: '2.0',
        id: 1,
        error: {
          code: -32000,
          message: 'Segments already transcribed',
          data: { code: 'ALREADY_TRANSCRIBED', data: { editedSegments: 1 } },
        },
      })}\n`,
    );
    const err = await pending;
    expect(err.appCode).toBe('ALREADY_TRANSCRIBED');
    expect(err.data).toEqual({ editedSegments: 1 });
  });

  it('call rejects on timeout', async () => {
    const child = spawnFake();
    const client = track(new EngineClient(child, { timeoutMs: 200 }));
    const err = await rejection(client.call('sleep', { seconds: 2 }));
    expect(err).toBeInstanceOf(EngineRpcError);
    expect(err.appCode).toBe('ENGINE_TIMEOUT');
    child.kill();
  });

  it('a per-call timeoutMs overrides the client default (I5: models:install needs more room)', async () => {
    const child = spawnFake();
    // Default timeout is short; this call's own override is long enough to survive the sleep.
    const client = track(new EngineClient(child, { timeoutMs: 200 }));
    const result = await client.call('sleep', { seconds: 0.5 }, { timeoutMs: 5_000 });
    expect(result).toEqual({ method: 'sleep', params: { seconds: 0.5 } });
    child.kill();
  });

  it('pending calls reject when engine exits', async () => {
    const child = spawnFake();
    const client = track(new EngineClient(child));
    const pending = client.call('sleep', { seconds: 5 });
    child.kill();
    const err = await rejection(pending);
    expect(err.appCode).toBe('ENGINE_UNAVAILABLE');
  });

  it('non-JSON stdout line is logged and ignored', async () => {
    const child = spawnFake('noise');
    const logged: string[] = [];
    const client = track(new EngineClient(child, { onProtocolNoise: (l) => logged.push(l) }));
    expect(await client.call('ping')).toEqual({ method: 'ping', params: {} });
    expect(logged).toEqual(['this is not json']);
    child.kill();
  });

  it('call after dispose rejects', async () => {
    const child = spawnFake();
    const client = new EngineClient(child);
    client.dispose('gone');
    const err = await rejection(client.call('x'));
    expect(err.appCode).toBe('ENGINE_UNAVAILABLE');
    child.kill();
  });
});
