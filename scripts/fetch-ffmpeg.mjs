#!/usr/bin/env node
// Download an LGPL FFmpeg build (BtbN FFmpeg-Builds, release 8.1) for development and packaging.
// The archive's SHA-256 is checked against the release's checksums.sha256 before extraction.
// Output: vendor/ffmpeg/<platform>-x64/{ffmpeg,ffprobe}[.exe] and LICENSE.txt
//
// Usage: node scripts/fetch-ffmpeg.mjs [--platform linux|win32]
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { chmodSync, copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const RELEASE = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest';
const ASSETS = {
  linux: 'ffmpeg-n8.1-latest-linux64-lgpl-8.1.tar.xz',
  win32: 'ffmpeg-n8.1-latest-win64-lgpl-8.1.zip',
};

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
if (process.argv.includes('--help') || process.argv.includes('-h')) {
  console.log('Usage: node scripts/fetch-ffmpeg.mjs [--platform linux|win32]');
  console.log('Downloads the LGPL FFmpeg build, verifies its SHA-256 and installs it in vendor/ffmpeg/<platform>-x64.');
  process.exit(0);
}
const argIdx = process.argv.indexOf('--platform');
const platform = argIdx > 0 ? process.argv[argIdx + 1] : process.platform;
if (!(platform in ASSETS)) {
  console.error(`Unsupported platform "${platform}". Use linux or win32.`);
  process.exit(2);
}
const asset = ASSETS[platform];
const exe = platform === 'win32' ? '.exe' : '';
const outDir = join(root, 'vendor', 'ffmpeg', `${platform}-x64`);

async function download(url) {
  const res = await fetch(url, { redirect: 'follow' });
  if (!res.ok) throw new Error(`GET ${url} failed: HTTP ${res.status}`);
  return Buffer.from(await res.arrayBuffer());
}

function findFile(dir, name) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) {
      const found = findFile(p, name);
      if (found) return found;
    } else if (entry === name) {
      return p;
    }
  }
  return null;
}

console.log(`Fetching checksums for ${asset}`);
const sums = (await download(`${RELEASE}/checksums.sha256`)).toString('utf8');
const line = sums.split('\n').find((l) => l.trim().endsWith(`  ${asset}`));
if (!line) throw new Error(`${asset} not listed in checksums.sha256`);
const expected = line.split(/\s+/)[0].toLowerCase();

console.log(`Downloading ${asset}`);
const archive = await download(`${RELEASE}/${asset}`);
const actual = createHash('sha256').update(archive).digest('hex');
if (actual !== expected) throw new Error(`SHA-256 mismatch for ${asset}: expected ${expected}, got ${actual}`);
console.log(`SHA-256 verified: ${actual}`);

const work = mkdtempSync(join(tmpdir(), 'ovi-ffmpeg-'));
try {
  const archivePath = join(work, asset);
  writeFileSync(archivePath, archive);
  const extract = join(work, 'x');
  mkdirSync(extract);
  const r = spawnSync('tar', ['-xf', archivePath, '-C', extract], { stdio: 'inherit' });
  if (r.status !== 0) throw new Error('extraction failed (tar)');

  mkdirSync(outDir, { recursive: true });
  for (const name of [`ffmpeg${exe}`, `ffprobe${exe}`]) {
    const src = findFile(extract, name);
    if (!src) throw new Error(`${name} not found in archive`);
    copyFileSync(src, join(outDir, name));
    if (!exe) chmodSync(join(outDir, name), 0o755);
  }
  const licence = findFile(extract, 'LICENSE.txt');
  if (licence) copyFileSync(licence, join(outDir, 'LICENSE.txt'));
  writeFileSync(join(outDir, 'SOURCE.txt'), `${RELEASE}/${asset}\nsha256 ${actual}\nfetched ${new Date().toISOString()}\n`);
} finally {
  rmSync(work, { recursive: true, force: true });
}

if (!existsSync(join(outDir, `ffprobe${exe}`))) process.exit(1);
console.log(`FFmpeg installed in ${outDir}`);
