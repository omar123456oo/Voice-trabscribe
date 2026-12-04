import { expect, test } from '@playwright/test';
import { readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { createProjectViaUi, freshDataDir, invoke, launch, makeAudioFixtures, stubOpenDialog, waitEngineReady, fillDialogField } from './app';

interface Rec {
  id: string;
  fileName: string;
  durationMs: number;
  status: string;
  original?: string;
}

test('imports wav, mp3, m4a and flac with correct durations; a fake file is refused; originals are untouched', async () => {
  const fx = makeAudioFixtures();
  const dataDir = freshDataDir();
  const { app, page } = await launch(dataDir);
  try {
    await waitEngineReady(page);
    const pid = await createProjectViaUi(page, 'Formats');
    await page.getByTestId('import').click();
    await stubOpenDialog(app, [fx.wav, fx.mp3, fx.m4a, fx.flac, fx.fake]);
    await page.getByTestId('pick-files').click();
    const rows = page.locator('[data-testid="candidates"] tbody tr');
    await expect(rows).toHaveCount(5);
    await expect(rows.nth(4).getByTestId('candidate-error')).toContainText('damaged or not a supported audio format');
    await expect(rows.nth(4).locator('input')).toBeDisabled();
    await expect(page.getByTestId('import-selected')).toContainText('4');
    await page.getByTestId('import-selected').click();
    await expect(page.locator('[data-testid="job-list"] tr[data-status="completed"]')).toHaveCount(4, { timeout: 30_000 });

    const recs = await invoke<Rec[]>(page, 'recordings:list', { projectId: pid });
    const byName = Object.fromEntries(recs.map((r) => [r.fileName, r]));
    expect(Object.keys(byName).sort()).toEqual(['tone.flac', 'tone.m4a', 'tone.mp3', 'إحاطة briefing.wav'].sort());
    const expected: Record<string, number> = { 'إحاطة briefing.wav': 6000, 'tone.mp3': 4000, 'tone.m4a': 3000, 'tone.flac': 5000 };
    for (const [name, ms] of Object.entries(expected)) {
      expect(byName[name].status).toBe('imported');
      expect(Math.abs(byName[name].durationMs - ms), name).toBeLessThan(100);
    }
    const sources: Record<string, string> = { 'إحاطة briefing.wav': fx.wav, 'tone.mp3': fx.mp3, 'tone.m4a': fx.m4a, 'tone.flac': fx.flac };
    for (const [name, src] of Object.entries(sources)) {
      const ext = src.slice(src.lastIndexOf('.'));
      const stored = join(dataDir, 'projects', pid, 'audio', 'original', `${byName[name].id}${ext}`);
      expect(readFileSync(stored).equals(readFileSync(src)), name).toBe(true);
      expect(statSync(stored).mode & 0o222, name).toBe(0);
    }
  } finally {
    await app.close();
  }
});

test('a queued import can be cancelled; projects can be renamed, archived, searched', async () => {
  const fx = makeAudioFixtures();
  const { app, page } = await launch(freshDataDir());
  try {
    await waitEngineReady(page);
    const pid = await createProjectViaUi(page, 'Ops North');
    await page.getByTestId('import').click();
    await stubOpenDialog(app, [fx.long, fx.mp3]);
    await page.getByTestId('pick-files').click();
    await page.getByTestId('import-selected').click();
    const queued = page.locator('[data-testid="job-list"] tr', { hasText: 'tone.mp3' });
    await queued.getByTestId('job-cancel').click();
    await expect(queued).toHaveAttribute('data-status', 'cancelled');
    await expect(page.locator('[data-testid="job-list"] tr', { hasText: 'long.wav' })).toHaveAttribute('data-status', 'completed', { timeout: 60_000 });
    const recs = await invoke<Rec[]>(page, 'recordings:list', { projectId: pid });
    expect(recs.map((r) => r.fileName)).toEqual(['long.wav']);

    // rename
    await page.getByTestId('nav-projects').click();
    await page.locator(`tr[data-project="${pid}"]`).getByTestId('rename').click();
    await fillDialogField(page, 'prompt-input', 'عمليات الشمال');
    await page.getByTestId('prompt-submit').click();
    await expect(page.getByRole('link', { name: 'عمليات الشمال' })).toBeVisible();

    // search
    await page.getByTestId('create-project').click();
    await fillDialogField(page, 'project-name', 'Other');
    await page.getByTestId('create-submit').click();
    await expect(page.getByRole('link', { name: 'Other', exact: true })).toBeVisible();
    await page.getByTestId('project-search').fill('الشمال');
    await expect(page.getByRole('link', { name: 'Other', exact: true })).toHaveCount(0);
    await expect(page.locator('[data-testid="project-table"] tbody tr')).toHaveCount(1);
    await expect(page.locator('[data-testid="project-table"] tbody tr')).toContainText('عمليات الشمال');
    await page.getByTestId('project-search').fill('');
    await expect(page.locator('[data-testid="project-table"] tbody tr')).toHaveCount(2);

    // archive hides it from the active list
    await page.locator(`tr[data-project="${pid}"]`).getByTestId('archive').click();
    await expect(page.locator(`tr[data-project="${pid}"]`)).toHaveCount(0);
    await page.getByTestId('status-archived').click();
    await expect(page.locator(`tr[data-project="${pid}"]`)).toBeVisible();
  } finally {
    await app.close();
  }
});
