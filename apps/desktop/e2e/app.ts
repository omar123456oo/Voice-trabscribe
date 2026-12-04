import { _electron as electron, type ElectronApplication, type Page } from '@playwright/test';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

export const APP_DIR = resolve(__dirname, '..');

export function freshDataDir(): string {
  // Space and Arabic on purpose: paths must survive both.
  return join(mkdtempSync(join(tmpdir(), 'ovi e2e ')), 'بيانات');
}

/** Chromium switches that replace the microphone with a generated test tone and auto-grant access. */
export const FAKE_MIC = ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'];

export async function launch(
  dataDir: string,
  env: Record<string, string> = {},
  switches: string[] = [],
): Promise<{ app: ElectronApplication; page: Page }> {
  const app = await electron.launch({
    args: [...switches, APP_DIR],
    cwd: APP_DIR,
    env: { ...process.env, OVI_DATA_DIR: dataDir, ...env } as Record<string, string>,
  });
  const page = await app.firstWindow();
  await page.waitForLoadState('domcontentloaded');
  return { app, page };
}

export async function waitEngineReady(page: Page): Promise<void> {
  await page.locator('[data-testid="engine-status"][data-state="ready"]').waitFor({ timeout: 30_000 });
}

/** Call an allowlisted IPC channel through the real preload bridge. */
export async function invoke<T = unknown>(page: Page, channel: string, payload: unknown = {}): Promise<T> {
  const r = (await page.evaluate(
    ([c, p]) => (window as unknown as { ovi: { invoke(c: string, p: unknown): Promise<unknown> } }).ovi.invoke(c, p),
    [channel, payload] as const,
  )) as { ok: boolean; data?: T; error?: { code: string; message: string } };
  if (!r.ok) throw new Error(`${channel}: ${r.error?.code} ${r.error?.message}`);
  return r.data as T;
}
