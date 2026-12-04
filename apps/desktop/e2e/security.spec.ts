import { expect, test } from '@playwright/test';
import { freshDataDir, launch, waitEngineReady } from './app';

test('renderer has no Node.js access and a minimal bridge', async () => {
  const { app, page } = await launch(freshDataDir());
  try {
    await waitEngineReady(page);
    const probe = await page.evaluate(() => ({
      require: typeof (window as unknown as { require?: unknown }).require,
      process: typeof (window as unknown as { process?: unknown }).process,
      oviKeys: Object.keys((window as unknown as { ovi: object }).ovi).sort(),
    }));
    expect(probe.require).toBe('undefined');
    expect(probe.process).toBe('undefined');
    expect(probe.oviKeys).toEqual(['invoke', 'on', 'platform']);
  } finally {
    await app.close();
  }
});

test('renderer network requests to the internet are blocked', async () => {
  const { app, page } = await launch(freshDataDir());
  try {
    const result = await page.evaluate(async () => {
      try {
        await fetch('https://example.com/');
        return 'fetched';
      } catch (e) {
        return 'blocked';
      }
    });
    expect(result).toBe('blocked');
  } finally {
    await app.close();
  }
});

test('unknown IPC channel is refused', async () => {
  const { app, page } = await launch(freshDataDir());
  try {
    const r = await page.evaluate(() =>
      (window as unknown as { ovi: { invoke: (c: string, p: unknown) => Promise<unknown> } }).ovi.invoke('fs:read', {}),
    );
    expect(r).toMatchObject({ ok: false });
  } finally {
    await app.close();
  }
});

test('invalid payload is refused by main', async () => {
  const { app, page } = await launch(freshDataDir());
  try {
    await waitEngineReady(page);
    const r = await page.evaluate(() =>
      (window as unknown as { ovi: { invoke: (c: string, p: unknown) => Promise<unknown> } }).ovi.invoke('projects:create', { name: '', evil: 1 }),
    );
    expect(r).toMatchObject({ ok: false, error: { code: 'INVALID_INPUT' } });
  } finally {
    await app.close();
  }
});
