import { expect, test } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createProjectViaUi, freshDataDir, launch, makeAudioFixtures, stubOpenDialog, waitEngineReady } from './app';

/** Make the native save dialog return this path (or cancel when null). */
async function stubSaveDialog(app: import('@playwright/test').ElectronApplication, path: string | null): Promise<void> {
  await app.evaluate(({ dialog }, p) => {
    dialog.showSaveDialog = (async () => (p ? { canceled: false, filePath: p } : { canceled: true, filePath: '' })) as typeof dialog.showSaveDialog;
  }, path);
}

function pdfText(path: string): string | null {
  try {
    return execFileSync('pdftotext', [path, '-'], { encoding: 'utf8' });
  } catch {
    return null;
  }
}

test('exports an imported recording to a PDF through the real engine; cancel writes nothing', async () => {
  const fx = makeAudioFixtures();
  const { app, page } = await launch(freshDataDir());
  try {
    await waitEngineReady(page);
    const projectName = 'تقرير Reports';
    await createProjectViaUi(page, projectName);
    await page.getByTestId('import').click();
    await stubOpenDialog(app, [fx.wav]);
    await page.getByTestId('pick-files').click();
    await page.getByTestId('import-selected').click();
    await expect(page.locator('[data-testid="job-list"] tr[data-status="completed"]')).toHaveCount(1, { timeout: 30_000 });

    await page.getByTestId('nav-reports').click();
    await expect(page.getByTestId('reports-table')).toContainText('إحاطة briefing.wav');
    const exportBtn = page.locator('[data-testid^="export-"]').first();

    await stubSaveDialog(app, null);
    await exportBtn.click();
    await expect(exportBtn).toBeEnabled();
    await expect(page.getByTestId('reports-saved')).toHaveCount(0);
    await expect(page.getByTestId('reports-error')).toHaveCount(0);

    const dest = join(mkdtempSync(join(tmpdir(), 'ovi e2e report ')), 'تقرير report.pdf');
    await stubSaveDialog(app, dest);
    await exportBtn.click();
    await expect(page.getByTestId('reports-saved')).toBeVisible();
    expect(readFileSync(dest).subarray(0, 5).toString()).toBe('%PDF-');

    const text = pdfText(dest);
    if (text !== null) {
      // Arabic is stored as shaped presentation forms, so only the Latin part is compared verbatim.
      expect(text).toMatch(/Recording: .*briefing\.wav/);
      expect(text).toMatch(/Duration: 0:0[56]/);
      expect(text).toContain('No transcript available yet.');
    }
  } finally {
    await app.close();
  }
});
