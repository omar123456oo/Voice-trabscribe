import { expect, test, type ElectronApplication, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { invoke, launch, stubOpenDialog, waitEngineReady } from './app';

/**
 * The main user flow with the REAL engine and models: upload or record speech, press Transcribe,
 * export the PDF, and check the PDF contains the spoken words.
 *
 * Needs installed models and speech files with their reference text, so it only runs with:
 *   OVI_REAL_FLOW=1 OVI_FLOW_DATA=<data dir with whisper installed>
 *   OVI_FLOW_EN_WAV / OVI_FLOW_EN_REF  English speech + what is said in it
 *   OVI_FLOW_AR_WAV / OVI_FLOW_AR_REF  Arabic speech + what is said in it
 * The window stays off screen (OVI_HIDE_WINDOW).
 */
const ENABLED = process.env.OVI_REAL_FLOW === '1';
const env = (k: string): string => process.env[k] ?? '';

test.skip(!ENABLED, 'real main-flow test runs only with OVI_REAL_FLOW=1');
test.setTimeout(20 * 60_000);
test.describe.configure({ mode: 'serial' });

interface Job {
  jobType: string;
  status: string;
  errorMessage?: string | null;
}

async function waitJob(page: Page, type: string, timeoutMs: number): Promise<void> {
  const start = Date.now();
  for (;;) {
    const jobs = await invoke<Job[]>(page, 'jobs:list', {});
    const mine = jobs.filter((j) => j.jobType === type);
    if (mine[0]?.status === 'failed') throw new Error(`${type} failed: ${mine[0].errorMessage ?? 'unknown'}`);
    if (mine[0]?.status === 'completed' && !mine.some((j) => j.status === 'queued' || j.status === 'running')) return;
    if (Date.now() - start > timeoutMs) throw new Error(`${type} timed out`);
    await page.waitForTimeout(1000);
  }
}

async function stubSaveDialog(app: ElectronApplication, path: string): Promise<void> {
  await app.evaluate(({ dialog }, p) => {
    dialog.showSaveDialog = (async () => ({ canceled: false, filePath: p })) as typeof dialog.showSaveDialog;
  }, path);
}

/** Words for comparison: Unicode-normalised (undoes Arabic presentation forms), no diacritics/punctuation. */
function words(text: string): string[] {
  return text
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[ً-ٰٟـ]/g, '')
    .replace(/[إأآ]/g, 'ا')
    .replace(/ى/g, 'ي')
    .replace(/ة/g, 'ه')
    .split(/[^\p{L}\p{N}]+/u)
    .filter((w) => w.length > 1);
}

/** Share of the reference words found in the PDF text (also matching visually reversed Arabic words). */
function coverage(reference: string, pdfText: string): number {
  const ref = words(reference);
  const got = new Set(words(pdfText));
  for (const w of [...got]) got.add([...w].reverse().join(''));
  return ref.filter((w) => got.has(w)).length / ref.length;
}

async function openProject(page: Page, name: string): Promise<void> {
  await page.getByTestId('nav-projects').click();
  await page.getByRole('link', { name, exact: true }).click();
  await expect(page.getByTestId('project-title')).toBeVisible();
}

/** Transcribe the first recording of the open project through the dialog, with automatic language. */
async function transcribeFirst(page: Page): Promise<void> {
  await selectFirst(page);
  await page.getByTestId('transcribe').click();
  await page.getByTestId('transcribe-submit').click();
  // The app opens Processing history once the task is accepted.
  await expect(page.getByTestId('tab-history')).toHaveAttribute('aria-selected', 'true');
  await waitJob(page, 'transcribe', 10 * 60_000);
  await selectFirst(page);
  await expect(page.locator('[data-testid="transcript-segments"] li').first()).toBeVisible({ timeout: 30_000 });
}

/** Select the project's first recording on the Recordings tab (the app selects it itself when alone). */
async function selectFirst(page: Page): Promise<void> {
  const row = page.locator('[data-testid="recordings-table"] tbody tr').first();
  // Starting a task switches the page to Processing history; come back to the recordings.
  await expect(async () => {
    await page.getByTestId('tab-recordings').click();
    await expect(row).toBeVisible({ timeout: 2000 });
  }).toPass({ timeout: 30_000 });
  if (!((await row.getAttribute('class')) ?? '').split(' ').includes('sel')) await row.locator('.rec-name').click();
  await expect(row).toHaveClass(/\bsel\b/);
}

/** Export the project's recording as a verbatim PDF (report A) from the Reports screen; returns its text. */
async function exportPdf(app: ElectronApplication, page: Page, projectName: string, out: string): Promise<string> {
  await page.getByTestId('nav-reports').click();
  await page.getByTestId('reports-project').selectOption({ label: projectName });
  await page.getByTestId('report-type').selectOption('A');
  await stubSaveDialog(app, out);
  await page.locator('[data-testid^="export-"]').first().click();
  await expect(page.getByTestId('reports-saved')).toBeVisible({ timeout: 120_000 });
  return execFileSync('pdftotext', [out, '-'], { encoding: 'utf8' });
}

async function createProject(page: Page, name: string): Promise<string> {
  return (await invoke<{ id: string }>(page, 'projects:create', { name })).id;
}

for (const lang of ['en', 'ar'] as const) {
  test(`upload ${lang} speech -> Transcribe -> PDF contains the spoken words`, async () => {
    const wav = env(`OVI_FLOW_${lang.toUpperCase()}_WAV`);
    const ref = readFileSync(env(`OVI_FLOW_${lang.toUpperCase()}_REF`), 'utf8');
    const out = join(mkdtempSync(join(tmpdir(), 'ovi-flow-')), `upload-${lang}.pdf`);
    const { app, page } = await launch(env('OVI_FLOW_DATA'), { OVI_HIDE_WINDOW: '1' });
    try {
      await waitEngineReady(page);
      const name = `Upload ${lang} ${Date.now()}`;
      await createProject(page, name);
      await openProject(page, name);
      await page.getByTestId('import').click();
      await stubOpenDialog(app, [wav]);
      await page.getByTestId('pick-files').click();
      await page.getByTestId('import-selected').click();
      await waitJob(page, 'import_audio', 60_000);
      await openProject(page, name);
      await transcribeFirst(page);
      const text = await exportPdf(app, page, name, out);
      const c = coverage(ref, text);
      console.log(`[upload ${lang}] PDF: ${out}\n[upload ${lang}] word coverage ${(c * 100).toFixed(0)}%`);
      expect(c).toBeGreaterThan(0.6);
    } finally {
      await app.close();
    }
  });
}

test('record en speech from the microphone -> Transcribe -> PDF contains the spoken words', async () => {
  const wav = env('OVI_FLOW_EN_WAV');
  const ref = readFileSync(env('OVI_FLOW_EN_REF'), 'utf8');
  const out = join(mkdtempSync(join(tmpdir(), 'ovi-flow-')), 'recorded-en.pdf');
  // The fake microphone plays the speech file (Chromium switch), so the recorder captures real speech.
  const mic = [
    '--use-fake-ui-for-media-stream',
    '--use-fake-device-for-media-stream',
    `--use-file-for-fake-audio-capture=${wav}`,
  ];
  let { app, page } = await launch(env('OVI_FLOW_DATA'), { OVI_HIDE_WINDOW: '1' }, mic);
  try {
    await waitEngineReady(page);
    const name = `Recorded en ${Date.now()}`;
    const pid = await createProject(page, name);
    await page.evaluate((id) => (location.hash = `#/recording/new?projectId=${id}`), pid);
    await expect(page.getByTestId('start')).toBeEnabled();
    await page.getByTestId('start').click();
    await expect(page.getByTestId('recorder-state')).toContainText('Recording');
    await page.waitForTimeout(17_000); // the speech file is 16 s long
    await page.getByTestId('stop').click();
    await expect(page.getByTestId('recorder-saved')).toBeVisible({ timeout: 15_000 });
    // Off-screen windows stop painting after the fake microphone ran, so continue in a fresh start
    // (which also shows the saved recording survives a restart).
    await app.close();
    ({ app, page } = await launch(env('OVI_FLOW_DATA'), { OVI_HIDE_WINDOW: '1' }));
    await waitEngineReady(page);
    await openProject(page, name);
    await transcribeFirst(page);
    const text = await exportPdf(app, page, name, out);
    const c = coverage(ref, text);
    console.log(`[recorded en] PDF: ${out}\n[recorded en] word coverage ${(c * 100).toFixed(0)}%`);
    expect(c).toBeGreaterThan(0.6);
  } finally {
    await app.close();
  }
});
