import { expect, test } from '@playwright/test';
import { freshDataDir, launch, waitEngineReady, fillDialogField } from './app';

const ARABIC = 'مشروع تجريبي – Test 1';

test('engine becomes ready and dashboard shows zero projects', async () => {
  const { app, page } = await launch(freshDataDir());
  try {
    await waitEngineReady(page);
    await expect(page.getByTestId('metric-projects')).toContainText('0');
    await expect(page.getByTestId('recent-empty')).toBeVisible();
    await expect(page.getByTestId('models-none')).toBeVisible();
    await page.screenshot({ path: 'test-results/dashboard-empty-en.png' });
  } finally {
    await app.close();
  }
});

test('create project with Arabic name updates the dashboard', async () => {
  const { app, page } = await launch(freshDataDir());
  try {
    await waitEngineReady(page);
    await page.getByTestId('create-project').click();
    await fillDialogField(page, 'project-name', ARABIC);
    await page.getByTestId('create-submit').click();
    await expect(page.getByTestId('recent-projects')).toContainText(ARABIC);
    await expect(page.getByTestId('metric-projects')).toContainText('1');
    const shown = await page.locator('.projects__name').first().textContent();
    expect(shown?.trim()).toBe(ARABIC);
    await page.screenshot({ path: 'test-results/dashboard-project-en.png' });
  } finally {
    await app.close();
  }
});

test('Arabic interface switches to right-to-left', async () => {
  const { app, page } = await launch(freshDataDir());
  try {
    await waitEngineReady(page);
    await page.getByTestId('lang-toggle').click();
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expect(page.locator('h1')).toHaveText('لوحة المعلومات');
    await page.screenshot({ path: 'test-results/dashboard-ar.png' });
  } finally {
    await app.close();
  }
});

test('planned screens show an honest empty state', async () => {
  const { app, page } = await launch(freshDataDir());
  try {
    await waitEngineReady(page);
    // Transcription (Phase 3) is real now: its model manager has no sample data, so it
    // shows its own honest empty state rather than the generic "planned" placeholder.
    await page.getByTestId('nav-transcription').click();
    await expect(page.getByTestId('models-empty')).toBeVisible();

    // Speakers (Phase 4) is real now: with no projects it shows its own empty state.
    await page.getByTestId('nav-speakers').click();
    await expect(page.getByTestId('speakers-no-projects')).toBeVisible();

    // Topics (Phase 5) is real now: with no projects it shows its own empty state.
    await page.getByTestId('nav-topics').click();
    await expect(page.getByTestId('topics-no-projects')).toBeVisible();

    // Reports and Settings are real screens now, not placeholders.
    await page.getByTestId('nav-reports').click();
    await expect(page.getByTestId('reports-no-projects')).toBeVisible();
    await page.getByTestId('nav-settings').click();
    await expect(page.getByTestId('settings-theme')).toBeVisible();
    await expect(page.getByTestId('planned-state')).toHaveCount(0);
  } finally {
    await app.close();
  }
});

test('global stylesheet and icon font are applied under the CSP', async () => {
  const { app, page } = await launch(freshDataDir());
  try {
    await waitEngineReady(page);
    const bg = await page.getByTestId('create-project').evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(bg).toBe('rgb(224, 161, 0)');
    await page.evaluate(() => document.fonts.ready);
    const iconFont = await page.evaluate(() => document.fonts.check('20px "Material Symbols Outlined"', 'add'));
    expect(iconFont).toBe(true);
    const iconWidth = await page.locator('.rail__logo').evaluate((el) => el.getBoundingClientRect().width);
    expect(iconWidth).toBeLessThan(40); // ligature rendered as a glyph, not as the word "graphic_eq"
  } finally {
    await app.close();
  }
});
