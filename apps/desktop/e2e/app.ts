import { _electron as electron, type ElectronApplication, type Page } from '@playwright/test';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

export const APP_DIR = resolve(__dirname, '..');

export function freshDataDir(): string {
  // Space and Arabic on purpose: paths must survive both.
  return join(mkdtempSync(join(tmpdir(), 'ovi e2e ')), 'بيانات');
}

export async function launch(dataDir: string, env: Record<string, string> = {}): Promise<{ app: ElectronApplication; page: Page }> {
  const app = await electron.launch({
    args: [APP_DIR],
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
