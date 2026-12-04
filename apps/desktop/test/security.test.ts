import { join, resolve, sep } from 'node:path';
import { describe, expect, it } from 'vitest';
import { CSP, isAllowedRequestUrl, isTrustedSender, resolveAppFile } from '../src/main/security';

describe('network filter', () => {
  it('network filter blocks https:// and allows app://', () => {
    expect(isAllowedRequestUrl('https://example.com/')).toBe(false);
    expect(isAllowedRequestUrl('http://127.0.0.1:8080/')).toBe(false);
    expect(isAllowedRequestUrl('ws://localhost/')).toBe(false);
    expect(isAllowedRequestUrl('ftp://x/')).toBe(false);
    expect(isAllowedRequestUrl('app://ovi/index.html')).toBe(true);
    expect(isAllowedRequestUrl('data:image/png;base64,AAAA')).toBe(true);
    expect(isAllowedRequestUrl('blob:app://ovi/123')).toBe(true);
    expect(isAllowedRequestUrl('devtools://devtools/bundled/x')).toBe(true);
    expect(isAllowedRequestUrl('not a url')).toBe(false);
    expect(isAllowedRequestUrl('ovi-media://recording/3f0c2f8e-6a8b-4c55-9d2e-0b9f8f0b7a11/original')).toBe(true);
  });

  it('trusts only app://ovi senders', () => {
    expect(isTrustedSender('app://ovi/index.html')).toBe(true);
    expect(isTrustedSender('app://ovi/projects')).toBe(true);
    expect(isTrustedSender('app://other/')).toBe(false);
    expect(isTrustedSender('file:///etc/passwd')).toBe(false);
    expect(isTrustedSender(undefined)).toBe(false);
  });

  it('CSP forbids remote sources', () => {
    expect(CSP).toContain("default-src 'self' app:");
    expect(CSP).toContain("object-src 'none'");
    expect(CSP).not.toMatch(/https?:/);
    expect(CSP).toContain("media-src 'self' blob: app: ovi-media:");
  });
});

describe('resolveAppFile', () => {
  const root = resolve('/srv/renderer');
  it('maps paths inside root', () => {
    expect(resolveAppFile(root, 'app://ovi/main.js')).toBe(join(root, 'main.js'));
    expect(resolveAppFile(root, 'app://ovi/assets/i18n/ar.json')).toBe(join(root, 'assets', 'i18n', 'ar.json'));
  });
  it('serves index.html for root and SPA routes', () => {
    expect(resolveAppFile(root, 'app://ovi/')).toBe(join(root, 'index.html'));
    expect(resolveAppFile(root, 'app://ovi/projects')).toBe(join(root, 'index.html'));
  });
  it('blocks traversal and foreign hosts', () => {
    for (const u of ['app://ovi/../../etc/passwd', 'app://ovi/%2e%2e/%2e%2e/etc/passwd.txt',
                     'app://ovi/a/..%2f..%2f..%2fetc/passwd.txt', 'app://ovi/..%5c..%5cwin.ini']) {
      const r = resolveAppFile(root, u);
      expect(r === null || r.startsWith(root + sep), u).toBe(true);
    }
    expect(resolveAppFile(root, 'app://evil/main.js')).toBeNull();
  });
});
