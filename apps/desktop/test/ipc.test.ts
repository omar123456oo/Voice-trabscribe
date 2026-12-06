import { describe, expect, it } from 'vitest';
import { IPC_CHANNELS, type EngineStatusDto } from '@ovi/shared-contracts';
import { engineEventForwarder, registerIpc, type EngineLike, type IpcMainLike } from '../src/main/ipc/register-ipc';
import { PathTokenStore } from '../src/main/path-tokens';
import { safeFileName } from '../src/main/dialogs';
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
    expect([...handlers.keys()].sort()).toEqual([...IPC_CHANNELS].sort());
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

  it('passes EngineRpcError data through to the IpcResult error', async () => {
    const { handlers } = setup(async () => {
      throw new EngineRpcError(-32000, 'Segments already transcribed', 'ALREADY_TRANSCRIBED', { editedSegments: 1 });
    });
    const r = await handlers.get('projects:create')!(goodEvent, { name: 'x' });
    expect(r).toEqual({
      ok: false,
      error: { code: 'ALREADY_TRANSCRIBED', message: 'Segments already transcribed', data: { editedSegments: 1 } },
    });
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

describe('main-handled audio channels', () => {
  const PID = '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11';
  const job = {
    id: '4f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a12',
    projectId: PID,
    recordingId: null,
    jobType: 'import_audio',
    label: 'a.wav',
    status: 'queued',
    progress: 0,
    stage: null,
    errorMessage: null,
    createdAt: '2026-12-04T00:00:00Z',
    startedAt: null,
    finishedAt: null,
  };

  function setupMain(picked: string[]) {
    const handlers = new Map<string, Handler>();
    const ipcMain: IpcMainLike = { handle: (c, fn) => void handlers.set(c, fn as Handler) };
    const calls: [string, unknown][] = [];
    const tokens = new PathTokenStore();
    const engine: EngineLike = {
      status: () => ({ state: 'ready' }),
      restart: async () => undefined,
      client: () =>
        ({
          call: async (m: string, p?: unknown) => {
            calls.push([m, p]);
            if (m === 'audio.probe') {
              const path = (p as { path: string }).path;
              return path.endsWith('bad.mp3')
                ? { fileName: 'bad.mp3', sizeBytes: 3, ok: false, error: { code: 'CORRUPT_FILE', message: 'damaged' } }
                : {
                    fileName: 'a.wav',
                    sizeBytes: 10,
                    ok: true,
                    info: { format: 'wav', codec: 'pcm_s16le', durationMs: 1000, sampleRate: 16000, channels: 1 },
                  };
            }
            if (m === 'audio.import') return (p as { paths: string[] }).paths.map(() => job);
            throw new Error('unexpected');
          },
        }) as never,
    };
    registerIpc(ipcMain, engine, () => undefined, { pickFiles: async () => picked, tokens });
    return { handlers, calls, tokens };
  }

  it('audio:pick-files probes each file and returns tokens, never paths', async () => {
    const { handlers, calls } = setupMain(['/home/u/a.wav', '/home/u/bad.mp3']);
    const r = (await handlers.get('audio:pick-files')!(goodEvent, {})) as { ok: true; data: { token: string; ok: boolean }[] };
    expect(r.ok).toBe(true);
    expect(r.data.map((c) => c.ok)).toEqual([true, false]);
    expect(JSON.stringify(r.data)).not.toContain('/home/u');
    expect(calls.map((c) => c[0])).toEqual(['audio.probe', 'audio.probe']);
  });

  it('audio:pick-files returns empty list when dialog cancelled', async () => {
    const { handlers, calls } = setupMain([]);
    expect(await handlers.get('audio:pick-files')!(goodEvent, {})).toEqual({ ok: true, data: [] });
    expect(calls).toEqual([]);
  });

  it('ipc audio:import resolves tokens and drops unknown ones', async () => {
    const { handlers, calls, tokens } = setupMain([]);
    const t = tokens.issue('/home/u/a.wav');
    const r = await handlers.get('audio:import')!(goodEvent, { projectId: PID, tokens: [t, 'x'.repeat(32)] });
    expect(r).toEqual({ ok: true, data: [job] });
    expect(calls).toEqual([['audio.import', { projectId: PID, paths: ['/home/u/a.wav'] }]]);
    const again = await handlers.get('audio:import')!(goodEvent, { projectId: PID, tokens: [t] });
    expect(again).toMatchObject({ ok: false, error: { code: 'SELECTION_EXPIRED' } });
  });

  it('job.updated notification forwarded as jobs:updated', () => {
    const sent: [string, unknown][] = [];
    const forward = engineEventForwarder((ch, payload) => sent.push([ch, payload]), () => undefined);
    forward('job.updated', job);
    forward('job.updated', { id: 'broken' });
    forward('something.else', {});
    expect(sent).toEqual([['jobs:updated', job]]);
  });
});

describe('main-handled model channels', () => {
  const model = {
    id: '4f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a12',
    kind: 'asr',
    name: 'whisper-small',
    version: '1.0.0',
    sizeBytes: 123,
    licence: 'MIT',
    status: 'verified',
    installedAt: '2026-12-04T00:00:00Z',
  };

  function setupModels(picked: string | null) {
    const handlers = new Map<string, Handler>();
    const ipcMain: IpcMainLike = { handle: (c, fn) => void handlers.set(c, fn as Handler) };
    const calls: [string, unknown][] = [];
    const callOpts: unknown[] = [];
    const tokens = new PathTokenStore();
    const engine: EngineLike = {
      status: () => ({ state: 'ready' }),
      restart: async () => undefined,
      client: () =>
        ({
          call: async (m: string, p?: unknown, opts?: unknown) => {
            calls.push([m, p]);
            callOpts.push(opts);
            if (m === 'models.install') return model;
            throw new Error('unexpected');
          },
        }) as never,
    };
    registerIpc(ipcMain, engine, () => undefined, {
      pickFiles: async () => [],
      tokens,
      pickModelPackage: async () => picked,
    });
    return { handlers, calls, callOpts, tokens };
  }

  it('models:pick-package issues a token for the chosen directory', async () => {
    const { handlers, calls } = setupModels('/home/u/models/whisper-small');
    const r = (await handlers.get('models:pick-package')!(goodEvent, {})) as { ok: true; data: { token: string } | null };
    expect(r.ok).toBe(true);
    expect(r.data?.token).toBeTypeOf('string');
    expect(JSON.stringify(r.data)).not.toContain('/home/u');
    expect(calls).toEqual([]);
  });

  it('models:pick-package returns null when dialog cancelled', async () => {
    const { handlers, calls } = setupModels(null);
    expect(await handlers.get('models:pick-package')!(goodEvent, {})).toEqual({ ok: true, data: null });
    expect(calls).toEqual([]);
  });

  it('models:install resolves the token and calls models.install with the path', async () => {
    const { handlers, calls, tokens } = setupModels(null);
    const t = tokens.issue('/home/u/models/whisper-small');
    const r = await handlers.get('models:install')!(goodEvent, { token: t });
    expect(r).toEqual({ ok: true, data: model });
    expect(calls).toEqual([['models.install', { path: '/home/u/models/whisper-small' }]]);
  });

  it('models:install uses a longer call timeout than the default (I5): hashing/copying a multi-GB package can exceed it', async () => {
    const { handlers, callOpts, tokens } = setupModels(null);
    const t = tokens.issue('/home/u/models/whisper-small');
    await handlers.get('models:install')!(goodEvent, { token: t });
    expect(callOpts).toHaveLength(1);
    expect((callOpts[0] as { timeoutMs?: number } | undefined)?.timeoutMs).toBeGreaterThan(30_000);
  });

  it('models:install rejects an expired or unknown token', async () => {
    const { handlers, calls } = setupModels(null);
    const r = await handlers.get('models:install')!(goodEvent, { token: 'x'.repeat(32) });
    expect(r).toMatchObject({ ok: false, error: { code: 'SELECTION_EXPIRED' } });
    expect(calls).toEqual([]);
  });
});

describe('recording:append', () => {
  it('sends pcm bytes base64-encoded to recordings.append', async () => {
    const { handlers, calls } = setup(async () => ({ bytes: 4 }));
    const RID = '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11';
    const r = await handlers.get('recording:append')!(goodEvent, { recordingId: RID, seq: 0, pcm: new Uint8Array([1, 2, 3, 4]) });
    expect(r).toEqual({ ok: true, data: { bytes: 4 } });
    expect(calls).toEqual([['recordings.append', { recordingId: RID, seq: 0, pcm: 'AQIDBA==' }]]);
    const odd = await handlers.get('recording:append')!(goodEvent, { recordingId: RID, seq: 1, pcm: new Uint8Array([1]) });
    expect(odd).toMatchObject({ ok: false, error: { code: 'INVALID_INPUT' } });
  });
});

describe('project backup channels', () => {
  const PID = '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11';
  const job = {
    id: '4f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a12',
    projectId: PID,
    recordingId: null,
    jobType: 'export_project',
    label: 'x.oviproj',
    status: 'queued',
    progress: 0,
    stage: null,
    errorMessage: null,
    createdAt: '2026-12-04T00:00:00Z',
    startedAt: null,
    finishedAt: null,
  };

  function setupBackup(dest: string | null, file: string | null) {
    const handlers = new Map<string, Handler>();
    const ipcMain: IpcMainLike = { handle: (c, fn) => void handlers.set(c, fn as Handler) };
    const calls: [string, unknown][] = [];
    const names: string[] = [];
    const engine: EngineLike = {
      status: () => ({ state: 'ready' }),
      restart: async () => undefined,
      client: () =>
        ({
          call: async (m: string, p?: unknown) => {
            calls.push([m, p]);
            if (m === 'projects.get') return { ...project, id: PID, name: 'تمرين: الشمال/1' };
            if (m === 'projects.export') return job;
            if (m === 'projects.restore') return { ...job, projectId: null, jobType: 'restore_project' };
            throw new Error(m);
          },
        }) as never,
    };
    registerIpc(ipcMain, engine, () => undefined, {
      pickFiles: async () => [],
      tokens: new PathTokenStore(),
      pickBackupDestination: async (n) => (names.push(n), dest),
      pickBackupFile: async () => file,
    });
    return { handlers, calls, names };
  }

  it('projects:export asks where to save and starts an export job', async () => {
    const { handlers, calls, names } = setupBackup('/home/u/b.oviproj', null);
    const r = await handlers.get('projects:export')!(goodEvent, { id: PID });
    expect(r).toEqual({ ok: true, data: job });
    expect(names).toEqual(['تمرين: الشمال/1']);
    expect(calls[1]).toEqual(['projects.export', { projectId: PID, destPath: '/home/u/b.oviproj' }]);
  });

  it('cancelled dialogs return null and start nothing', async () => {
    const { handlers, calls } = setupBackup(null, null);
    expect(await handlers.get('projects:export')!(goodEvent, { id: PID })).toEqual({ ok: true, data: null });
    expect(await handlers.get('projects:restore')!(goodEvent, {})).toEqual({ ok: true, data: null });
    expect(calls.map((c) => c[0])).toEqual(['projects.get']);
  });

  it('projects:restore starts a restore job for the chosen file', async () => {
    const { handlers, calls } = setupBackup(null, '/home/u/b.oviproj');
    const r = (await handlers.get('projects:restore')!(goodEvent, {})) as { ok: boolean; data: { jobType: string } };
    expect(r.data.jobType).toBe('restore_project');
    expect(calls).toEqual([['projects.restore', { archivePath: '/home/u/b.oviproj' }]]);
  });
});

describe('reports:export', () => {
  const RID = '22222222-2222-4222-8222-222222222222';
  function setup(dest: string | null) {
    const handlers = new Map<string, Handler>();
    const ipcMain: IpcMainLike = { handle: (c, fn) => void handlers.set(c, fn as Handler) };
    const calls: [string, unknown][] = [];
    const names: string[] = [];
    const engine: EngineLike = {
      status: () => ({ state: 'ready' }),
      restart: async () => undefined,
      client: () =>
        ({
          call: async (m: string, p?: unknown) => {
            calls.push([m, p]);
            if (m === 'reports.export') return { sizeBytes: 4321 };
            throw new Error(m);
          },
        }) as never,
    };
    registerIpc(ipcMain, engine, () => undefined, {
      pickFiles: async () => [],
      tokens: new PathTokenStore(),
      pickReportDestination: async (n) => (names.push(n), dest),
    });
    return { handlers, calls, names };
  }

  it('asks where to save, then exports to that path', async () => {
    const { handlers, calls, names } = setup('/home/u/r.pdf');
    const r = await handlers.get('reports:export')!(goodEvent, { recordingId: RID, defaultName: 'تمرين - a.wav' });
    expect(r).toEqual({ ok: true, data: { sizeBytes: 4321 } });
    expect(names).toEqual(['تمرين - a.wav']);
    expect(calls).toEqual([['reports.export', { recordingId: RID, destPath: '/home/u/r.pdf' }]]);
  });

  it('a cancelled dialog returns null and never calls the engine', async () => {
    const { handlers, calls } = setup(null);
    const r = await handlers.get('reports:export')!(goodEvent, { recordingId: RID, defaultName: 'x' });
    expect(r).toEqual({ ok: true, data: null });
    expect(calls).toEqual([]);
  });
});

describe('safeFileName', () => {
  it('removes characters Windows forbids', () => {
    expect(safeFileName('تمرين: الشمال/1?')).toBe('تمرين الشمال 1');
    expect(safeFileName('a<b>c|d"e*.')).toBe('a b c d e');
    expect(safeFileName('   ')).toBe('project');
  });
});
