import { extname, join, normalize, resolve, sep } from 'node:path';
import type { BrowserWindow, Session } from 'electron';

export const APP_ORIGIN = 'app://ovi';

export const CSP = [
  "default-src 'self' app:",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self'",
  "media-src 'self' blob: app: ovi-media:",
  "connect-src 'self' app: ovi-media:",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'none'",
  "frame-ancestors 'none'",
].join('; ');

const ALLOWED_SCHEMES = new Set(['app:', 'file:', 'data:', 'blob:', 'devtools:', 'chrome-extension:', 'ovi-media:']);

/** Offline enforcement: only local schemes may be requested. */
export function isAllowedRequestUrl(url: string): boolean {
  try {
    return ALLOWED_SCHEMES.has(new URL(url).protocol);
  } catch {
    return false;
  }
}

/** IPC is accepted only from our own renderer origin. */
export function isTrustedSender(url: string | undefined | null): boolean {
  if (!url) return false;
  try {
    const u = new URL(url);
    return u.protocol === 'app:' && u.host === 'ovi';
  } catch {
    return false;
  }
}

/**
 * Map an app:// URL to a file under rendererRoot. Paths without an extension are SPA routes and
 * resolve to index.html. Returns null for foreign hosts or anything that would escape the root.
 */
export function resolveAppFile(rendererRoot: string, url: string): string | null {
  let u: URL;
  try {
    u = new URL(url);
  } catch {
    return null;
  }
  if (u.protocol !== 'app:' || u.host !== 'ovi') return null;
  const root = resolve(rendererRoot);
  let rel: string;
  try {
    rel = decodeURIComponent(u.pathname);
  } catch {
    return null;
  }
  if (rel.includes('\0')) return null;
  rel = rel.replace(/^\/+/, '');
  if (rel === '' || extname(rel) === '') return join(root, 'index.html');
  const full = resolve(root, normalize(rel));
  if (!full.startsWith(root + sep)) return null;
  return full;
}

/** Apply network blocking, navigation guards and permission policy to a window and its session. */
export function applySecurity(session: Session, win: BrowserWindow, log: (m: string) => void): void {
  session.webRequest.onBeforeRequest((details, callback) => {
    const allowed = isAllowedRequestUrl(details.url);
    if (!allowed) log(`blocked network request: ${details.url}`);
    callback({ cancel: !allowed });
  });

  session.webRequest.onHeadersReceived((details, callback) => {
    callback({ responseHeaders: { ...details.responseHeaders, 'Content-Security-Policy': [CSP] } });
  });

  session.setPermissionRequestHandler((_wc, permission, callback) => {
    callback(permission === 'media');
  });
  session.setPermissionCheckHandler((_wc, permission) => permission === 'media');

  win.webContents.on('will-navigate', (event, url) => {
    if (!url.startsWith(`${APP_ORIGIN}/`)) {
      event.preventDefault();
      log(`blocked navigation: ${url}`);
    }
  });
  win.webContents.on('will-redirect', (event, url) => {
    if (!url.startsWith(`${APP_ORIGIN}/`)) event.preventDefault();
  });
  win.webContents.setWindowOpenHandler(({ url }) => {
    log(`blocked window.open: ${url}`);
    return { action: 'deny' };
  });
}
