import { expect, test } from '@playwright/test';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { freshDataDir, launch, waitEngineReady, fillDialogField } from './app';

test('project and language persist after restart', async () => {
  const dataDir = freshDataDir();
  let { app, page } = await launch(dataDir);
  await waitEngineReady(page);
  await page.getByTestId('create-project').click();
  await fillDialogField(page, 'project-name', 'Persistent project');
  await page.getByTestId('create-submit').click();
  await expect(page.getByTestId('recent-projects')).toContainText('Persistent project');
  await page.getByTestId('lang-toggle').click();
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
  await app.close();

  ({ app, page } = await launch(dataDir));
  try {
    await waitEngineReady(page);
    await expect(page.getByTestId('recent-projects')).toContainText('Persistent project');
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
  } finally {
    await app.close();
  }
});

test('missing Python shows engine error state with retry', async () => {
  const { app, page } = await launch(freshDataDir(), { OVI_PYTHON: join(tmpdir(), 'no-such-python-ovi') });
  try {
    await expect(page.locator('[data-testid="engine-status"][data-state="error"]')).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId('engine-error')).toBeVisible();
    await expect(page.getByTestId('engine-retry')).toBeVisible();
    await page.screenshot({ path: 'test-results/engine-error.png' });
    await page.getByTestId('engine-retry').click();
    await expect(page.locator('[data-testid="engine-status"][data-state="error"]')).toBeVisible({ timeout: 30_000 });
    expect(app.windows().length).toBe(1);
  } finally {
    await app.close();
  }
});

test('second launch on the same data folder exits without starting another engine', async () => {
  const { spawn } = await import('node:child_process');
  const { readFileSync } = await import('node:fs');
  const dataDir = freshDataDir();
  const { app, page } = await launch(dataDir);
  try {
    await waitEngineReady(page);
    const electronPath = require('electron') as unknown as string;
    const second = spawn(electronPath, ['.'], { cwd: join(__dirname, '..'), env: { ...process.env, OVI_DATA_DIR: dataDir } });
    const code = await new Promise<number | null>((res) => second.on('exit', (c) => res(c)));
    expect(code).toBe(0);
    const mainLog = readFileSync(join(dataDir, 'logs', 'main.log'), 'utf8');
    expect(mainLog.match(/starting; data dir=/g)?.length).toBe(1);
  } finally {
    await app.close();
  }
});
