import { spawn, type ChildProcessWithoutNullStreams } from 'node:child_process';
import { EventEmitter } from 'node:events';
import { mkdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import type { EngineStatusDto } from '@ovi/shared-contracts';
import { RotatingFileWriter } from '../logging';
import { EngineClient } from './engine-client';

export interface EngineProcessOptions {
  pythonPath: string;
  engineDir: string;
  dataDir: string;
  logDir: string;
  /** Extra environment variables for the engine. */
  env?: Record<string, string>;
  /** Delay before each automatic restart; its length is the restart budget per window. */
  restartDelaysMs?: number[];
  restartWindowMs?: number;
  startupTimeoutMs?: number;
  stopGraceMs?: number;
  callTimeoutMs?: number;
  onLog?: (level: 'info' | 'warn' | 'error', message: string) => void;
}

interface PlatformInfo {
  platform: NodeJS.Platform;
  appRoot: string;
  resourcesPath: string;
}

/** Locate the Python interpreter and engine directory for dev and packaged builds. */
export function resolveEnginePaths(
  isPackaged: boolean,
  env: NodeJS.ProcessEnv,
  info: PlatformInfo,
): { pythonPath: string; engineDir: string } {
  const win = info.platform === 'win32';
  let engineDir = isPackaged ? join(info.resourcesPath, 'engine') : join(resolve(info.appRoot, '..', '..'), 'services', 'ai-engine');
  if (env.OVI_ENGINE_DIR) engineDir = env.OVI_ENGINE_DIR;
  let pythonPath: string;
  if (env.OVI_PYTHON) pythonPath = env.OVI_PYTHON;
  else if (isPackaged) pythonPath = win ? join(engineDir, 'python', 'python.exe') : join(engineDir, 'python', 'bin', 'python3');
  else pythonPath = win ? join(engineDir, '.venv', 'Scripts', 'python.exe') : join(engineDir, '.venv', 'bin', 'python');
  return { pythonPath, engineDir };
}

/** FFmpeg directory passed to the engine as OVI_FFMPEG_DIR. */
export function resolveFfmpegDir(isPackaged: boolean, env: NodeJS.ProcessEnv, info: PlatformInfo): string {
  if (env.OVI_FFMPEG_DIR) return env.OVI_FFMPEG_DIR;
  if (isPackaged) return join(info.resourcesPath, 'ffmpeg');
  const platformDir = info.platform === 'win32' ? 'win32-x64' : 'linux-x64';
  return join(resolve(info.appRoot, '..', '..'), 'vendor', 'ffmpeg', platformDir);
}

/** Supervises the Python engine child process: start, ready detection, restart policy, shutdown. */
export class EngineProcess extends EventEmitter {
  private child: ChildProcessWithoutNullStreams | null = null;
  private rpc: EngineClient | null = null;
  private current: EngineStatusDto = { state: 'stopped' };
  private crashTimes: number[] = [];
  private stopping = false;
  private startupTimer: NodeJS.Timeout | null = null;
  private restartTimer: NodeJS.Timeout | null = null;
  private log: RotatingFileWriter | null = null;
  private extraEnv: Record<string, string>;

  constructor(private readonly opts: EngineProcessOptions) {
    super();
    this.extraEnv = { ...(opts.env ?? {}) };
  }

  status(): EngineStatusDto {
    return this.current;
  }

  client(): EngineClient {
    if (!this.rpc) throw new Error('engine not started');
    return this.rpc;
  }

  /** Replace extra environment variables used on the next (re)start. */
  setEnv(env: Record<string, string>): void {
    this.extraEnv = { ...this.extraEnv, ...env };
  }

  async start(): Promise<void> {
    this.stopping = false;
    this.spawnChild();
  }

  async restart(): Promise<void> {
    await this.stop();
    this.crashTimes = [];
    await this.start();
  }

  /** Ask the engine to shut down over RPC, close stdin, and kill it after the grace period. */
  async stop(): Promise<void> {
    this.stopping = true;
    this.clearTimers();
    const child = this.child;
    if (child && child.exitCode === null && child.signalCode === null) {
      const exited = new Promise<void>((res) => child.once('exit', () => res()));
      this.rpc?.call('system.shutdown').catch(() => undefined);
      setTimeout(() => child.stdin.end(), 50);
      const grace = this.opts.stopGraceMs ?? 5000;
      const killer = setTimeout(() => child.kill('SIGKILL'), grace);
      await exited;
      clearTimeout(killer);
    }
    this.child = null;
    this.log?.close();
    this.log = null;
    this.setStatus({ state: 'stopped' });
  }

  private spawnChild(): void {
    const o = this.opts;
    mkdirSync(o.dataDir, { recursive: true });
    if (!this.log) this.log = new RotatingFileWriter(join(o.logDir, 'engine.log'));
    this.setStatus({ state: 'starting' });

    let child: ChildProcessWithoutNullStreams;
    try {
      child = spawn(o.pythonPath, ['-m', 'app.main', '--data-dir', o.dataDir], {
        cwd: o.engineDir,
        env: {
          ...process.env,
          PYTHONUNBUFFERED: '1',
          PYTHONIOENCODING: 'utf-8',
          PYTHONUTF8: '1',
          HF_HUB_OFFLINE: '1',
          TRANSFORMERS_OFFLINE: '1',
          ...this.extraEnv,
        },
        stdio: ['pipe', 'pipe', 'pipe'],
        windowsHide: true,
      });
    } catch (e) {
      this.fail(`AI engine could not be started: ${(e as Error).message}`);
      return;
    }
    this.child = child;
    const rpc = new EngineClient(child, {
      timeoutMs: o.callTimeoutMs,
      onProtocolNoise: (line) => this.writeLog(`[protocol noise] ${line}\n`),
    });
    this.rpc = rpc;

    rpc.onNotification((method, params) => {
      if (child !== this.child) return;
      if (method !== 'engine.ready') {
        this.emit('notification', method, params);
        return;
      }
      if (this.startupTimer) clearTimeout(this.startupTimer);
      const p = (params ?? {}) as { engineVersion?: unknown; schemaRevision?: unknown };
      this.setStatus({
        state: 'ready',
        ...(typeof p.engineVersion === 'string' ? { engineVersion: p.engineVersion } : {}),
        ...(typeof p.schemaRevision === 'string' ? { schemaRevision: p.schemaRevision } : {}),
      });
    });

    child.stderr.on('data', (chunk: Buffer) => this.writeLog(chunk));

    child.once('error', (err) => {
      if (child !== this.child) return;
      this.child = null;
      this.fail(`AI engine could not be started: ${err.message}`);
    });

    child.once('exit', (code, signal) => {
      if (child !== this.child) return;
      this.child = null;
      if (this.startupTimer) clearTimeout(this.startupTimer);
      if (this.stopping) return;
      this.writeLog(`[engine exited code=${code} signal=${signal}]\n`);
      this.onCrash(code, signal);
    });

    this.startupTimer = setTimeout(() => {
      if (child !== this.child || this.current.state === 'ready') return;
      this.stopping = true;
      child.kill('SIGKILL');
      this.fail('AI engine did not become ready in time');
    }, o.startupTimeoutMs ?? 60_000);
  }

  private onCrash(code: number | null, signal: NodeJS.Signals | null): void {
    const delays = this.opts.restartDelaysMs ?? [1000, 2000, 4000];
    const windowMs = this.opts.restartWindowMs ?? 60_000;
    const now = Date.now();
    this.crashTimes = this.crashTimes.filter((t) => now - t < windowMs);
    if (this.crashTimes.length >= delays.length) {
      this.fail(`AI engine stopped unexpectedly (exit code ${code ?? signal}). Automatic restarts exhausted.`);
      return;
    }
    const delay = delays[this.crashTimes.length];
    this.crashTimes.push(now);
    this.opts.onLog?.('warn', `engine exited (code ${code ?? signal}); restarting in ${delay} ms`);
    this.setStatus({ state: 'starting', message: 'Restarting AI engine' });
    this.restartTimer = setTimeout(() => {
      if (!this.stopping) this.spawnChild();
    }, delay);
  }

  private fail(message: string): void {
    this.clearTimers();
    this.opts.onLog?.('error', message);
    this.setStatus({ state: 'error', message });
  }

  private clearTimers(): void {
    if (this.startupTimer) clearTimeout(this.startupTimer);
    if (this.restartTimer) clearTimeout(this.restartTimer);
    this.startupTimer = this.restartTimer = null;
  }

  private writeLog(data: string | Buffer): void {
    try {
      this.log?.write(data);
    } catch {
      /* logging must never crash the supervisor */
    }
  }

  private setStatus(s: EngineStatusDto): void {
    this.current = s;
    this.emit('status', s);
  }
}
