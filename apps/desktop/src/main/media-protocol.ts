import { createReadStream } from 'node:fs';
import { realpath, stat } from 'node:fs/promises';
import { extname, join, sep } from 'node:path';
import { Readable } from 'node:stream';

export const MEDIA_SCHEME = 'ovi-media';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const VARIANTS = new Set(['original', 'peaks', 'enhanced']);

const MEDIA_MIME: Record<string, string> = {
  '.wav': 'audio/wav',
  '.mp3': 'audio/mpeg',
  '.m4a': 'audio/mp4',
  '.mp4': 'audio/mp4',
  '.aac': 'audio/aac',
  '.flac': 'audio/flac',
  '.ogg': 'audio/ogg',
  '.oga': 'audio/ogg',
  '.opus': 'audio/ogg',
  '.webm': 'audio/webm',
  '.json': 'application/json',
};

export type MediaVariant = 'original' | 'peaks' | 'enhanced';

/** `ovi-media://recording/<uuid>/<original|peaks>` → its parts, or null for anything else. */
export function parseMediaUrl(url: string): { id: string; variant: MediaVariant } | null {
  let u: URL;
  try {
    u = new URL(url);
  } catch {
    return null;
  }
  if (u.protocol !== `${MEDIA_SCHEME}:` || u.host !== 'recording') return null;
  const parts = u.pathname.split('/').filter(Boolean);
  if (parts.length !== 2 || !UUID.test(parts[0]) || !VARIANTS.has(parts[1])) return null;
  return { id: parts[0], variant: parts[1] as MediaVariant };
}

/**
 * Parse a single-range `Range` header against a file size.
 * null = no header (serve everything); 'invalid' = respond 416.
 */
export function parseRange(header: string | null, size: number): { start: number; end: number } | null | 'invalid' {
  if (header === null) return null;
  const m = /^bytes=(\d*)-(\d*)$/.exec(header.trim());
  if (!m || (m[1] === '' && m[2] === '') || size <= 0) return 'invalid';
  if (m[1] === '') {
    const n = Number(m[2]);
    if (n === 0) return 'invalid';
    return { start: Math.max(0, size - n), end: size - 1 };
  }
  const start = Number(m[1]);
  const end = m[2] === '' ? size - 1 : Math.min(Number(m[2]), size - 1);
  if (start >= size || end < start) return 'invalid';
  return { start, end };
}

function notFound(): Response {
  return new Response('Not found', { status: 404 });
}

/**
 * Protocol handler that streams recording files. The engine maps id+variant to a path; the
 * handler re-checks that the real path (symlinks resolved) is inside <dataDir>/projects.
 */
export function createMediaHandler(
  dataDir: string,
  lookup: (id: string, variant: MediaVariant) => Promise<string>,
): (request: Request) => Promise<Response> {
  return async (request) => {
    const parsed = parseMediaUrl(request.url);
    if (!parsed) return notFound();
    let file: string;
    let size: number;
    try {
      const root = await realpath(join(dataDir, 'projects'));
      file = await realpath(await lookup(parsed.id, parsed.variant));
      if (!file.startsWith(root + sep)) return notFound();
      const st = await stat(file);
      if (!st.isFile()) return notFound();
      size = st.size;
    } catch {
      return notFound();
    }
    const headers = new Headers({
      'Content-Type': MEDIA_MIME[extname(file).toLowerCase()] ?? 'application/octet-stream',
      'Accept-Ranges': 'bytes',
      'Cache-Control': 'no-store',
      'X-Content-Type-Options': 'nosniff',
    });
    const range = parseRange(request.headers.get('Range'), size);
    if (range === 'invalid') {
      headers.set('Content-Range', `bytes */${size}`);
      return new Response(null, { status: 416, headers });
    }
    const { start, end } = range ?? { start: 0, end: size - 1 };
    headers.set('Content-Length', String(size === 0 ? 0 : end - start + 1));
    if (range) headers.set('Content-Range', `bytes ${start}-${end}/${size}`);
    const body =
      size === 0 ? null : (Readable.toWeb(createReadStream(file, { start, end })) as unknown as ReadableStream);
    return new Response(body, { status: range ? 206 : 200, headers });
  };
}
