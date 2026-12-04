import { _electron as electron, expect, type ElectronApplication, type Page } from '@playwright/test';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, writeFileSync } from 'node:fs';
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

const FFMPEG = resolve(
  APP_DIR, '..', '..', 'vendor', 'ffmpeg',
  process.platform === 'win32' ? 'win32-x64' : 'linux-x64',
  process.platform === 'win32' ? 'ffmpeg.exe' : 'ffmpeg',
);

/** Generate a test file with the project's FFmpeg. */
export function ffmpeg(args: string[]): void {
  const r = spawnSync(FFMPEG, ['-hide_banner', '-loglevel', 'error', '-y', ...args]);
  if (r.status !== 0) throw new Error(`ffmpeg failed: ${r.stderr}`);
}

export interface AudioFixtures {
  dir: string;
  wav: string;
  mp3: string;
  m4a: string;
  flac: string;
  fake: string;
  long: string;
}

/** Tone files in several formats (durations: wav 6 s, mp3 4 s, m4a 3 s, flac 5 s, long 3600 s). */
export function makeAudioFixtures(): AudioFixtures {
  const dir = mkdtempSync(join(tmpdir(), 'ovi e2e audio '));
  const f = (name: string) => join(dir, name);
  const tone = (secs: number, out: string, extra: string[] = []) =>
    ffmpeg(['-f', 'lavfi', '-i', `sine=frequency=440:duration=${secs}`, '-ar', '16000', ...extra, out]);
  tone(6, f('إحاطة briefing.wav'));
  tone(4, f('tone.mp3'));
  tone(3, f('tone.m4a'), ['-c:a', 'aac']);
  tone(5, f('tone.flac'));
  tone(3600, f('long.wav'));
  writeFileSync(f('fake.mp3'), 'this is not audio');
  return {
    dir,
    wav: f('إحاطة briefing.wav'),
    mp3: f('tone.mp3'),
    m4a: f('tone.m4a'),
    flac: f('tone.flac'),
    fake: f('fake.mp3'),
    long: f('long.wav'),
  };
}

/** Make the native open dialog return these paths. */
export async function stubOpenDialog(app: ElectronApplication, paths: string[]): Promise<void> {
  await app.evaluate(({ dialog }, p) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: p })) as typeof dialog.showOpenDialog;
  }, paths);
}

/**
 * Type into a dialog field. Waits until the dialog has moved focus into the field: text typed
 * before Angular binds the form would be overwritten (a person cannot type there before focus).
 */
export async function fillDialogField(page: Page, testId: string, text: string): Promise<void> {
  const field = page.getByTestId(testId);
  await expect(field).toBeFocused();
  await field.fill(text);
}

/** Create a project from the Projects screen and open it. */
export async function createProjectViaUi(page: Page, name: string): Promise<string> {
  await page.getByTestId('nav-projects').click();
  await page.getByTestId('create-project').click();
  await fillDialogField(page, 'project-name', name);
  await page.getByTestId('create-submit').click();
  await page.getByRole('link', { name, exact: true }).click();
  await expect(page.getByTestId('project-title')).toContainText(name);
  return page.url().split('/projects/')[1];
}
