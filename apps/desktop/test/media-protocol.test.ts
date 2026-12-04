import { mkdirSync, mkdtempSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { createMediaHandler, parseMediaUrl, parseRange } from '../src/main/media-protocol';

const RID = '3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11';

describe('parseRange', () => {
  it('range parser handles a-b, a-, -n and rejects invalid', () => {
    expect(parseRange(null, 100)).toBeNull();
    expect(parseRange('bytes=0-9', 100)).toEqual({ start: 0, end: 9 });
    expect(parseRange('bytes=10-', 100)).toEqual({ start: 10, end: 99 });
    expect(parseRange('bytes=-20', 100)).toEqual({ start: 80, end: 99 });
    expect(parseRange('bytes=90-500', 100)).toEqual({ start: 90, end: 99 });
    expect(parseRange('bytes=-500', 100)).toEqual({ start: 0, end: 99 });
    for (const bad of ['bytes=100-', 'bytes=9-3', 'bytes=abc', 'items=0-1', 'bytes=0-1,5-6', 'bytes=-0', 'bytes=-']) {
      expect(parseRange(bad, 100), bad).toBe('invalid');
    }
    expect(parseRange('bytes=0-', 0)).toBe('invalid');
  });
});

describe('parseMediaUrl', () => {
  it('accepts only recording/<uuid>/<variant>', () => {
    expect(parseMediaUrl(`ovi-media://recording/${RID}/original`)).toEqual({ id: RID, variant: 'original' });
    expect(parseMediaUrl(`ovi-media://recording/${RID}/peaks`)).toEqual({ id: RID, variant: 'peaks' });
    expect(parseMediaUrl(`ovi-media://recording/${RID}/../../etc`)).toBeNull();
    expect(parseMediaUrl(`ovi-media://other/${RID}/original`)).toBeNull();
    expect(parseMediaUrl(`ovi-media://recording/not-a-uuid/original`)).toBeNull();
    expect(parseMediaUrl(`app://ovi/recording/${RID}/original`)).toBeNull();
  });
});

function setupDir() {
  const dataDir = mkdtempSync(join(tmpdir(), 'ovi-media-'));
  const audioDir = join(dataDir, 'projects', 'p1', 'audio', 'original');
  mkdirSync(audioDir, { recursive: true });
  const file = join(audioDir, `${RID}.wav`);
  writeFileSync(file, Buffer.from(Array.from({ length: 100 }, (_, i) => i)));
  return { dataDir, file };
}

const req = (url: string, range?: string) => new Request(url, range ? { headers: { Range: range } } : undefined);

describe('media handler', () => {
  it('serves the whole file and byte ranges', async () => {
    const { dataDir, file } = setupDir();
    const handler = createMediaHandler(dataDir, async () => file);
    const full = await handler(req(`ovi-media://recording/${RID}/original`));
    expect(full.status).toBe(200);
    expect(full.headers.get('Accept-Ranges')).toBe('bytes');
    expect(full.headers.get('Content-Type')).toBe('audio/wav');
    expect(full.headers.get('Content-Length')).toBe('100');
    expect(new Uint8Array(await full.arrayBuffer()).length).toBe(100);

    const part = await handler(req(`ovi-media://recording/${RID}/original`, 'bytes=10-19'));
    expect(part.status).toBe(206);
    expect(part.headers.get('Content-Range')).toBe('bytes 10-19/100');
    expect([...new Uint8Array(await part.arrayBuffer())]).toEqual([10, 11, 12, 13, 14, 15, 16, 17, 18, 19]);

    const bad = await handler(req(`ovi-media://recording/${RID}/original`, 'bytes=200-'));
    expect(bad.status).toBe(416);
    expect(bad.headers.get('Content-Range')).toBe('bytes */100');
  });

  it('media protocol refuses paths outside projects dir', async () => {
    const { dataDir } = setupDir();
    const outside = join(dataDir, 'secret.wav');
    writeFileSync(outside, 'x');
    const link = join(dataDir, 'projects', 'p1', 'audio', 'original', 'link.wav');
    symlinkSync(outside, link);
    for (const p of [outside, link, '/etc/passwd', join(dataDir, 'projects', '..', 'secret.wav')]) {
      const handler = createMediaHandler(dataDir, async () => p);
      const r = await handler(req(`ovi-media://recording/${RID}/original`));
      expect(r.status, p).toBe(404);
    }
  });

  it('returns 404 for unknown recordings and bad urls', async () => {
    const { dataDir } = setupDir();
    const handler = createMediaHandler(dataDir, async () => {
      throw new Error('NOT_FOUND');
    });
    expect((await handler(req(`ovi-media://recording/${RID}/original`))).status).toBe(404);
    expect((await handler(req(`ovi-media://recording/x/original`))).status).toBe(404);
  });
});
