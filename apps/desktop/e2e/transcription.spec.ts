import { expect, test } from '@playwright/test';
import { resolve } from 'node:path';
import type { TranscriptSegmentDto } from '@ovi/shared-contracts';
import { createProjectViaUi, freshDataDir, invoke, launch, makeAudioFixtures, stubOpenDialog, waitEngineReady } from './app';

/**
 * Runs entirely against the fake engine fixture (OVI_ENGINE_DIR / OVI_PYTHON below), which fakes
 * projects/audio/models/transcription/transcripts statefully in-memory. This keeps the test from
 * needing a real downloaded ASR model — real faster-whisper accuracy is covered by Task 11.
 */
const FAKE_ENGINE_ENV = {
  OVI_ENGINE_DIR: resolve(__dirname, '..', 'test', 'fixtures', 'fake-engine'),
  OVI_PYTHON: 'python3',
};

test('import, transcribe against the fake engine, edit a segment, and see it persist after reload', async () => {
  const fx = makeAudioFixtures();
  const dataDir = freshDataDir();
  const { app, page } = await launch(dataDir, FAKE_ENGINE_ENV);
  try {
    await waitEngineReady(page);
    const projectName = 'Transcription E2E';
    const pid = await createProjectViaUi(page, projectName);

    await page.getByTestId('import').click();
    await stubOpenDialog(app, [fx.wav]);
    await page.getByTestId('pick-files').click();
    await expect(page.locator('[data-testid="candidates"] tbody tr')).toHaveCount(1);
    await page.getByTestId('import-selected').click();
    await expect(page.locator('[data-testid="job-list"] tr[data-status="completed"]')).toHaveCount(1, { timeout: 30_000 });

    await page.getByRole('link', { name: 'Open project' }).click();
    await expect(page.getByTestId('project-title')).toContainText(projectName);

    const recordingRow = page.locator('[data-testid="recordings-table"] tbody tr').first();
    await recordingRow.click();
    await expect(page.getByTestId('transcribe')).toBeEnabled();

    await page.getByTestId('transcribe').click();
    await page.getByTestId('transcribe-submit').click();

    await page.getByTestId('tab-history').click();
    await expect(page.locator('[data-testid="job-list"] tr[data-status="completed"]')).toHaveCount(2, { timeout: 30_000 });
    await page.getByTestId('tab-recordings').click();

    await expect(page.getByTestId('transcript')).toBeVisible();
    const segments = page.locator('[data-testid="transcript-segments"] li[data-segment]');
    await expect(segments).toHaveCount(2);

    const recordings = await invoke<{ id: string }[]>(page, 'recordings:list', { projectId: pid });
    const recordingId = recordings[0].id;
    const before = await invoke<TranscriptSegmentDto[]>(page, 'transcripts:list', { recordingId });
    expect(before).toHaveLength(2);
    const target = before[0];

    const textarea = page.locator(`[data-testid="segment-text"][data-segment="${target.id}"]`);
    await textarea.fill('Edited by the e2e test.');
    await textarea.blur();

    await expect
      .poll(async () => {
        const after = await invoke<TranscriptSegmentDto[]>(page, 'transcripts:list', { recordingId });
        return after.find((s) => s.id === target.id)?.editedText;
      })
      .toBe('Edited by the e2e test.');

    const afterEdit = (await invoke<TranscriptSegmentDto[]>(page, 'transcripts:list', { recordingId })).find((s) => s.id === target.id)!;
    expect(afterEdit.isUserModified).toBe(true);
    expect(afterEdit.originalText).toBe(target.originalText);

    // Reload the renderer (the fake engine process itself keeps running, so its in-memory state survives).
    await page.reload();
    await waitEngineReady(page);
    await page.getByTestId('nav-projects').click();
    await page.getByRole('link', { name: projectName, exact: true }).click();
    await page.locator('[data-testid="recordings-table"] tbody tr').first().click();
    await expect(page.getByTestId('transcript')).toBeVisible();
    await expect(page.locator(`[data-testid="segment-text"][data-segment="${target.id}"]`)).toHaveValue('Edited by the e2e test.');

    const persisted = (await invoke<TranscriptSegmentDto[]>(page, 'transcripts:list', { recordingId })).find((s) => s.id === target.id)!;
    expect(persisted.editedText).toBe('Edited by the e2e test.');
    expect(persisted.originalText).toBe(target.originalText);

    // Re-transcribing the same (already-transcribed, hand-edited) recording must ask for
    // confirmation (C1: the fake engine now refuses transcription.start the same way the real
    // engine does, instead of silently replacing), and the transcript panel must refresh once the
    // replace job finishes (I6), picking up the new canned segments in place of the edited ones.
    await page.getByTestId('transcribe').click();
    await page.getByTestId('transcribe-submit').click();
    await expect(page.getByTestId('confirm-message')).toBeVisible();
    await page.getByTestId('confirm-ok').click();

    await page.getByTestId('tab-history').click();
    await expect(page.locator('[data-testid="job-list"] tr[data-status="completed"]')).toHaveCount(3, { timeout: 30_000 });
    await page.getByTestId('tab-recordings').click();

    await expect(page.getByTestId('transcript')).toBeVisible();
    await expect(page.locator('[data-testid="transcript-segments"] li[data-segment]')).toHaveCount(2);
    const afterReplace = await invoke<TranscriptSegmentDto[]>(page, 'transcripts:list', { recordingId });
    expect(afterReplace.every((s) => !s.isUserModified)).toBe(true);
    expect(afterReplace.some((s) => s.id === target.id)).toBe(false);
  } finally {
    await app.close();
  }
});
