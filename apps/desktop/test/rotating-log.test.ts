import { mkdtempSync, readdirSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { RotatingFileWriter } from '../src/main/logging';

describe('RotatingFileWriter', () => {
  it('rotates at maxBytes and keeps at most maxFiles', () => {
    const dir = mkdtempSync(join(tmpdir(), 'ovi-log-'));
    const w = new RotatingFileWriter(join(dir, 'engine.log'), { maxBytes: 100, maxFiles: 3 });
    for (let i = 0; i < 20; i++) w.write(`line ${i} ${'x'.repeat(40)}\n`);
    w.close();
    const files = readdirSync(dir).sort();
    expect(files).toEqual(['engine.log', 'engine.log.1', 'engine.log.2']);
    expect(readFileSync(join(dir, 'engine.log'), 'utf8')).toContain('line 19');
  });

  it('creates missing directory', () => {
    const dir = join(mkdtempSync(join(tmpdir(), 'ovi-log-')), 'a b', 'سجلات');
    const w = new RotatingFileWriter(join(dir, 'x.log'));
    w.write('مرحبا\n');
    w.close();
    expect(readFileSync(join(dir, 'x.log'), 'utf8')).toBe('مرحبا\n');
  });
});
