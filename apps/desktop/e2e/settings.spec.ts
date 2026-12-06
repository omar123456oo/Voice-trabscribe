import { expect, test } from '@playwright/test';
import { freshDataDir, launch, waitEngineReady } from './app';

test('theme and language chosen in Settings apply immediately and survive a restart', async () => {
  const dataDir = freshDataDir();
  let { app, page } = await launch(dataDir);
  try {
    await waitEngineReady(page);
    await page.getByTestId('nav-settings').click();
    await page.getByTestId('theme-dark').click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    expect(bg).toBe('rgb(18, 24, 31)');
    await page.getByTestId('lang-ar').click();
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expect(page.locator('h1')).toHaveText('الإعدادات');
    await page.screenshot({ path: 'test-results/settings-dark-ar.png' });
  } finally {
    await app.close();
  }

  ({ app, page } = await launch(dataDir));
  try {
    await waitEngineReady(page);
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
  } finally {
    await app.close();
  }
});
