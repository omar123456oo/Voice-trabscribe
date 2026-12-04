import { expect, test, type Page } from '@playwright/test';
import { openSync, readSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { FAKE_MIC, freshDataDir, invoke, launch, waitEngineReady } from './app';

interface Rec {
  id: string;
  status: string;
  durationMs: number | null;
  note: string | null;
  sampleRate: number | null;
}

async function expectPlays(page: Page): Promise<void> {
  const player = page.getByTestId('player');
  await player.getByTestId('play').click();
  await expect
    .poll(() => player.locator('audio').evaluate((a: HTMLAudioElement) => a.currentTime), { timeout: 10_000 })
    .toBeGreaterThan(0.3);
  await player.getByTestId('play').click();
}

async function createProject(page: Page, name: string): Promise<string> {
  const p = await invoke<{ id: string }>(page, 'projects:create', { name });
  return p.id;
}

test('live recording: record, pause, resume, stop saves a read-only WAV', async () => {
  const dataDir = freshDataDir();
  const { app, page } = await launch(dataDir, {}, FAKE_MIC);
  try {
    await waitEngineReady(page);
    const pid = await createProject(page, 'Live test');
    await page.evaluate((id) => (location.hash = `#/recording/new?projectId=${id}`), pid);
    await expect(page.getByTestId('start')).toBeEnabled();
    await page.getByTestId('start').click();
    await expect(page.getByTestId('recorder-state')).toContainText('Recording');
    await expect(page.getByTestId('recorder-clock')).toHaveText('0:03', { timeout: 10_000 });
    await page.getByTestId('pause').click();
    const pausedAt = await page.getByTestId('recorder-clock').textContent();
    await page.waitForTimeout(1000);
    await expect(page.getByTestId('recorder-clock')).toHaveText(pausedAt!);
    await page.getByTestId('resume').click();
    await expect(page.getByTestId('recorder-clock')).toHaveText('0:05', { timeout: 10_000 });
    await page.getByTestId('stop').click();
    await expect(page.getByTestId('recorder-saved')).toBeVisible({ timeout: 15_000 });

    const recs = await invoke<Rec[]>(page, 'recordings:list', { projectId: pid });
    expect(recs).toHaveLength(1);
    expect(recs[0].status).toBe('imported');
    // 3 s + 2 s recorded; the paused second is not recorded
    expect(recs[0].durationMs).toBeGreaterThan(4500);
    expect(recs[0].durationMs).toBeLessThan(5900);
    const file = join(dataDir, 'projects', pid, 'audio', 'original', `${recs[0].id}.wav`);
    expect(statSync(file).mode & 0o222).toBe(0);
    const head = Buffer.alloc(4);
    readSync(openSync(file, 'r'), head, 0, 4, 0);
    expect(head.toString('ascii')).toBe('RIFF');
    const peaks = await invoke<{ peaks: number[] }>(page, 'recordings:peaks', { id: recs[0].id });
    expect(peaks.peaks.some((v) => v > 0.01)).toBe(true); // the fake microphone plays a tone

    await page.getByTestId('nav-projects').click();
    await page.getByRole('link', { name: 'Live test' }).click();
    await expectPlays(page);
  } finally {
    await app.close();
  }
});

test('live recording survives a crash and is recovered at next start', async () => {
  const dataDir = freshDataDir();
  let { app, page } = await launch(dataDir, {}, FAKE_MIC);
  const pid = await (async () => {
    await waitEngineReady(page);
    const id = await createProject(page, 'Crash test');
    await page.evaluate((x) => (location.hash = `#/recording/new?projectId=${x}`), id);
    await page.getByTestId('start').click();
    await expect(page.getByTestId('recorder-clock')).toHaveText('0:02', { timeout: 10_000 });
    return id;
  })();
  app.process().kill('SIGKILL');
  await new Promise((r) => setTimeout(r, 1500));

  ({ app, page } = await launch(dataDir));
  try {
    await waitEngineReady(page);
    const recs = await invoke<Rec[]>(page, 'recordings:list', { projectId: pid });
    expect(recs).toHaveLength(1);
    expect(recs[0].status).toBe('recovered');
    expect(recs[0].note).toContain('Recovered');
    expect(recs[0].durationMs).toBeGreaterThan(1500);
    await page.getByTestId('nav-projects').click();
    await page.getByRole('link', { name: 'Crash test' }).click();
    await expect(page.getByTestId('recording-status')).toHaveText('Recovered');
    await expectPlays(page);
  } finally {
    await app.close();
  }
});
