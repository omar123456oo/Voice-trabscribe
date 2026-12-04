import { closeSync, existsSync, mkdirSync, openSync, renameSync, statSync, unlinkSync, writeSync } from 'node:fs';
import { dirname } from 'node:path';

export interface RotatingOptions {
  maxBytes?: number;
  maxFiles?: number;
}

/** Append-only log file that rotates to .1 … .(maxFiles-1) when it exceeds maxBytes. */
export class RotatingFileWriter {
  private fd: number | null = null;
  private size = 0;
  private readonly maxBytes: number;
  private readonly maxFiles: number;

  constructor(
    private readonly path: string,
    opts: RotatingOptions = {},
  ) {
    this.maxBytes = opts.maxBytes ?? 10 * 1024 * 1024;
    this.maxFiles = Math.max(1, opts.maxFiles ?? 5);
    mkdirSync(dirname(path), { recursive: true });
    this.open();
  }

  write(text: string | Buffer): void {
    const buf = typeof text === 'string' ? Buffer.from(text, 'utf8') : text;
    if (this.size > 0 && this.size + buf.length > this.maxBytes) this.rotate();
    if (this.fd === null) this.open();
    writeSync(this.fd as number, buf);
    this.size += buf.length;
  }

  close(): void {
    if (this.fd !== null) closeSync(this.fd);
    this.fd = null;
  }

  private open(): void {
    this.fd = openSync(this.path, 'a');
    this.size = existsSync(this.path) ? statSync(this.path).size : 0;
  }

  private rotate(): void {
    this.close();
    const oldest = `${this.path}.${this.maxFiles - 1}`;
    if (this.maxFiles === 1) {
      unlinkSync(this.path);
    } else {
      if (existsSync(oldest)) unlinkSync(oldest);
      for (let i = this.maxFiles - 2; i >= 1; i--) {
        const from = `${this.path}.${i}`;
        if (existsSync(from)) renameSync(from, `${this.path}.${i + 1}`);
      }
      renameSync(this.path, `${this.path}.1`);
    }
    this.open();
  }
}
