import { spawn } from 'node:child_process';
import { join } from 'node:path';

export const FAKE_ENGINE_DIR = join(__dirname, 'fixtures', 'fake-engine');
export const PYTHON = process.platform === 'win32' ? 'python' : 'python3';

export function spawnFake(mode = 'normal', extraEnv: Record<string, string> = {}) {
  return spawn(PYTHON, ['-m', 'app.main'], {
    cwd: FAKE_ENGINE_DIR,
    env: { ...process.env, FAKE_MODE: mode, ...extraEnv },
    stdio: ['pipe', 'pipe', 'pipe'],
  });
}

export function waitFor(cond: () => boolean, timeoutMs = 10000): Promise<void> {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const tick = () => {
      if (cond()) return resolve();
      if (Date.now() - start > timeoutMs) return reject(new Error('waitFor timed out'));
      setTimeout(tick, 20);
    };
    tick();
  });
}
