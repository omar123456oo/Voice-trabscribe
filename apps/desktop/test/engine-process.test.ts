import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import type { EngineStatusDto } from '@ovi/shared-contracts';
import { EngineProcess, resolveEnginePaths, resolveFfmpegDir } from '../src/main/engine/engine-process';
import { FAKE_ENGINE_DIR, PYTHON, waitFor } from './helpers';

const procs: EngineProcess[] = [];
afterEach(async () => {
  for (const p of procs.splice(0)) await p.stop();
});

function make(mode: string, extra: Partial<ConstructorParameters<typeof EngineProcess>[0]> = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'ovi engine ')); // space on purpose
  const p = new EngineProcess({
    pythonPath: PYTHON,
    engineDir: FAKE_ENGINE_DIR,
    dataDir: join(dir, 'بيانات'),
    logDir: join(dir, 'logs'),
    env: { FAKE_MODE: mode, FAKE_COUNTER: join(dir, 'starts.txt') },
    restartDelaysMs: [10, 20, 40],
    ...extra,
  });
  procs.push(p);
  return { p, dir };
}

describe('resolveEnginePaths', () => {
  it('uses .venv/bin/python on linux in dev', () => {
    const r = resolveEnginePaths(false, {}, { platform: 'linux', appRoot: '/repo/apps/desktop', resourcesPath: '/x' });
    expect(r.engineDir).toBe(join('/repo', 'services', 'ai-engine'));
    expect(r.pythonPath).toBe(join('/repo', 'services', 'ai-engine', '.venv', 'bin', 'python'));
  });

  it('returns Scripts\\python.exe on win32', () => {
    const r = resolveEnginePaths(false, {}, { platform: 'win32', appRoot: '/repo/apps/desktop', resourcesPath: '/x' });
    expect(r.pythonPath).toBe(join('/repo', 'services', 'ai-engine', '.venv', 'Scripts', 'python.exe'));
  });

  it('OVI_PYTHON overrides interpreter', () => {
    const r = resolveEnginePaths(false, { OVI_PYTHON: '/opt/py' }, { platform: 'linux', appRoot: '/r/a/b', resourcesPath: '/x' });
    expect(r.pythonPath).toBe('/opt/py');
  });

  it('OVI_ENGINE_DIR overrides the engine directory', () => {
    const r = resolveEnginePaths(false, { OVI_ENGINE_DIR: '/opt/fake-engine' }, { platform: 'linux', appRoot: '/r/a/b', resourcesPath: '/x' });
    expect(r.engineDir).toBe('/opt/fake-engine');
    expect(r.pythonPath).toBe(join('/opt/fake-engine', '.venv', 'bin', 'python'));
  });

  it('packaged build uses resources/engine', () => {
    const r = resolveEnginePaths(true, {}, { platform: 'win32', appRoot: '/a', resourcesPath: '/res' });
    expect(r.engineDir).toBe(join('/res', 'engine'));
    expect(r.pythonPath).toBe(join('/res', 'engine', 'python', 'python.exe'));
  });
});

describe('resolveFfmpegDir', () => {
  it('dev uses repo vendor dir per platform', () => {
    expect(resolveFfmpegDir(false, {}, { platform: 'linux', appRoot: '/repo/apps/desktop', resourcesPath: '/x' })).toBe(
      join('/repo', 'vendor', 'ffmpeg', 'linux-x64'),
    );
    expect(resolveFfmpegDir(false, {}, { platform: 'win32', appRoot: '/repo/apps/desktop', resourcesPath: '/x' })).toBe(
      join('/repo', 'vendor', 'ffmpeg', 'win32-x64'),
    );
  });
  it('packaged uses resources/ffmpeg and env overrides', () => {
    expect(resolveFfmpegDir(true, {}, { platform: 'win32', appRoot: '/a', resourcesPath: '/res' })).toBe(join('/res', 'ffmpeg'));
    expect(resolveFfmpegDir(true, { OVI_FFMPEG_DIR: '/opt/ff' }, { platform: 'win32', appRoot: '/a', resourcesPath: '/res' })).toBe('/opt/ff');
  });
});

describe('EngineProcess', () => {
  it('reaches ready and serves calls', async () => {
    const { p } = make('normal');
    const states: EngineStatusDto[] = [];
    p.on('status', (s: EngineStatusDto) => states.push(s));
    await p.start();
    await waitFor(() => p.status().state === 'ready');
    expect(p.status()).toMatchObject({ state: 'ready', engineVersion: 'fake', schemaRevision: '0001' });
    expect(states[0].state).toBe('starting');
    expect(await p.client().call('ping')).toEqual({ method: 'ping', params: {} });
  });

  it('writes engine stderr to engine.log', async () => {
    const { p, dir } = make('crash', { restartDelaysMs: [] });
    await p.start();
    await waitFor(() => p.status().state === 'error');
    expect(() => readFileSync(join(dir, 'logs', 'engine.log'), 'utf8')).not.toThrow();
  });

  it('reports error when interpreter is missing', async () => {
    const { p } = make('normal', { pythonPath: join(tmpdir(), 'no-such-python') });
    await p.start();
    await waitFor(() => p.status().state === 'error');
    expect(p.status().message).toMatch(/could not be started/i);
  });

  it('restart gives up after 3 crashes in 60s and reports error', async () => {
    const { p, dir } = make('crash');
    await p.start();
    await waitFor(() => p.status().state === 'error', 5000);
    const starts = readFileSync(join(dir, 'starts.txt'), 'utf8').trim().split('\n').length;
    expect(starts).toBe(4); // first start + 3 restarts
    expect(p.status().message).toMatch(/stopped unexpectedly/i);
  });

  it('manual restart after error starts again', async () => {
    const { p } = make('crash');
    await p.start();
    await waitFor(() => p.status().state === 'error', 5000);
    p.setEnv({ FAKE_MODE: 'normal' });
    await p.restart();
    await waitFor(() => p.status().state === 'ready');
  });

  it('error state when ready never arrives', async () => {
    const { p } = make('silent', { startupTimeoutMs: 300, restartDelaysMs: [] });
    await p.start();
    await waitFor(() => p.status().state === 'error');
    expect(p.status().message).toMatch(/did not become ready/i);
  });

  it('stop() shuts down via RPC and reports stopped', async () => {
    const { p } = make('normal');
    await p.start();
    await waitFor(() => p.status().state === 'ready');
    await p.stop();
    expect(p.status().state).toBe('stopped');
  });

  it('stop() kills child that ignores shutdown after grace period', async () => {
    const { p } = make('ignore-shutdown', { stopGraceMs: 300 });
    await p.start();
    await waitFor(() => p.status().state === 'ready');
    const t0 = Date.now();
    await p.stop();
    expect(Date.now() - t0).toBeLessThan(3000);
    expect(p.status().state).toBe('stopped');
  });
});

describe('engine notifications', () => {
  it('emits engine notifications other than engine.ready', async () => {
    const { p } = make('normal');
    const seen: [string, unknown][] = [];
    p.on('notification', (m: string, params: unknown) => seen.push([m, params]));
    await p.start();
    await waitFor(() => p.status().state === 'ready');
    await p.client().call('notify', { id: 'j1' });
    await waitFor(() => seen.length > 0);
    expect(seen).toEqual([['job.updated', { id: 'j1' }]]);
  });
});
