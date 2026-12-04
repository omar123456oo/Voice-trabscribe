import { expect, test } from '@playwright/test';
import { existsSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { freshDataDir, launch, makeAudioFixtures, stubOpenDialog, waitEngineReady, fillDialogField } from './app';

test('import audio into a project, play it, then delete the project', async () => {
  const dataDir = freshDataDir();
  const { wav: tone, fake } = makeAudioFixtures();
  const { app, page } = await launch(dataDir);
  try {
    await waitEngineReady(page);
    await page.getByTestId('nav-projects').click();
    await page.getByTestId('create-project').click();
    await fillDialogField(page, 'project-name', 'تمرين الشمال');
    await page.getByTestId('create-submit').click();
    await page.getByRole('link', { name: 'تمرين الشمال' }).click();
    await expect(page.getByTestId('project-title')).toContainText('تمرين الشمال');
    await expect(page.getByTestId('no-recordings')).toBeVisible();

    await page.getByTestId('import').click();
    await stubOpenDialog(app, [tone, fake]);
    await page.getByTestId('pick-files').click();
    const rows = page.locator('[data-testid="candidates"] tbody tr');
    await expect(rows).toHaveCount(2);
    await expect(rows.nth(0)).toContainText('00:00:06');
    await expect(rows.nth(1).getByTestId('candidate-error')).toContainText('damaged');
    await page.getByTestId('import-selected').click();
    await page.getByRole('link', { name: 'Open project' }).click();

    await expect(page.getByTestId('recording-status')).toHaveText('Ready', { timeout: 20_000 });
    await expect(page.locator('[data-testid="recordings-table"]')).toContainText('إحاطة briefing.wav');

    // Playback over ovi-media:// with range requests
    const player = page.getByTestId('player');
    await expect(player.getByTestId('player-time')).toContainText('/ 00:00:06');
    await player.getByTestId('play').click();
    await expect.poll(async () => player.locator('audio').evaluate((a: HTMLAudioElement) => a.currentTime), { timeout: 10_000 }).toBeGreaterThan(0.5);
    await player.getByTestId('play').click();

    await page.getByTestId('tab-history').click();
    await expect(page.getByTestId('job-list')).toContainText('Done');

    const pid = page.url().split('/projects/')[1];
    expect(existsSync(join(dataDir, 'projects', pid))).toBe(true);
    await page.getByTestId('delete-project').click();
    await expect(page.getByTestId('confirm-message')).toContainText('تمرين الشمال');
    await page.getByTestId('confirm-ok').click();
    await expect(page.getByTestId('projects-empty')).toBeVisible();
    expect(existsSync(join(dataDir, 'projects', pid))).toBe(false);
  } finally {
    await app.close();
  }
});

test('media protocol refuses paths that are not recordings', async () => {
  const { app, page } = await launch(freshDataDir());
  try {
    await waitEngineReady(page);
    // The renderer cannot read cross-origin statuses (no CORS headers by design); ask the session directly.
    const status = await app.evaluate(async ({ session }) => {
      const urls = [
        'ovi-media://recording/../../etc/passwd',
        'ovi-media://recording/3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11/original',
        'ovi-media://other/x',
      ];
      const out: number[] = [];
      for (const u of urls) out.push((await session.defaultSession.fetch(u)).status);
      return out;
    });
    expect(status).toEqual([404, 404, 404]);
  } finally {
    await app.close();
  }
});

test('export a project to .oviproj and restore it', async () => {
  const dataDir = freshDataDir();
  const { wav: tone } = makeAudioFixtures();
  const backup = join(mkdtempSync(join(tmpdir(), 'ovi e2e backup ')), 'نسخة.oviproj');
  const { app, page } = await launch(dataDir);
  try {
    await waitEngineReady(page);
    await page.getByTestId('nav-projects').click();
    await page.getByTestId('create-project').click();
    await fillDialogField(page, 'project-name', 'Backup me');
    await page.getByTestId('create-submit').click();
    await page.getByRole('link', { name: 'Backup me' }).click();
    await page.getByTestId('import').click();
    await stubOpenDialog(app, [tone]);
    await page.getByTestId('pick-files').click();
    await page.getByTestId('import-selected').click();
    await page.getByRole('link', { name: 'Open project' }).click();
    await expect(page.getByTestId('recording-status')).toHaveText('Ready', { timeout: 20_000 });

    await app.evaluate(({ dialog }, p) => {
      dialog.showSaveDialog = (async () => ({ canceled: false, filePath: p })) as typeof dialog.showSaveDialog;
    }, backup);
    await page.getByTestId('export').click();
    await expect(page.locator('[data-testid="job-list"] tr[data-status="completed"]', { hasText: 'نسخة.oviproj' })).toBeVisible({ timeout: 20_000 });
    expect(existsSync(backup)).toBe(true);

    await page.getByTestId('nav-projects').click();
    await stubOpenDialog(app, [backup]);
    await page.getByTestId('restore-project').click();
    await expect(page.getByRole('link', { name: 'Backup me (restored)' })).toBeVisible({ timeout: 20_000 });
    await page.getByRole('link', { name: 'Backup me (restored)' }).click();
    await expect(page.getByTestId('recording-status')).toHaveText('Ready');
    await expect(page.getByTestId('player').getByTestId('player-time')).toContainText('/ 00:00:06');
  } finally {
    await app.close();
  }
});
