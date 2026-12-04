import { randomBytes } from 'node:crypto';

/**
 * Maps opaque tokens to file paths chosen in a native dialog. The renderer only ever sees tokens,
 * so it cannot ask the main process to read an arbitrary path. Tokens expire and are single use.
 */
export class PathTokenStore {
  private readonly entries = new Map<string, { path: string; expires: number }>();

  constructor(
    private readonly ttlMs = 10 * 60 * 1000,
    private readonly now: () => number = Date.now,
  ) {}

  issue(path: string): string {
    this.prune();
    const token = randomBytes(24).toString('base64url');
    this.entries.set(token, { path, expires: this.now() + this.ttlMs });
    return token;
  }

  /** Return the path for a token and forget the token. Null when unknown or expired. */
  resolve(token: string): string | null {
    const e = this.entries.get(token);
    if (!e) return null;
    this.entries.delete(token);
    return e.expires >= this.now() ? e.path : null;
  }

  size(): number {
    return this.entries.size;
  }

  private prune(): void {
    const now = this.now();
    for (const [k, v] of this.entries) if (v.expires < now) this.entries.delete(k);
  }
}
