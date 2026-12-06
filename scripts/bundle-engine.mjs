#!/usr/bin/env node
// Prepare everything the installer ships next to the Electron app, under apps/desktop/build/:
//   engine/          the Python engine source (app/, alembic.ini)
//   engine/python/   a relocatable CPython 3.12 (python-build-standalone, PSF + MIT) with the engine's
//                    locked runtime dependencies installed (uv export --frozen --no-dev)
//   ffmpeg/          the vendored LGPL FFmpeg build for this platform (scripts/fetch-ffmpeg.mjs)
//   licences/        third-party licence notices
//
// Must run on the target OS: native wheels (onnxruntime, sherpa-onnx, llama-cpp-python, ctranslate2)
// cannot be cross-installed. Needs network once, at build time only; the installed app never downloads.
//
//   node scripts/bundle-engine.mjs            (uses the newest 3.12 install_only build)
//   PBS_TAG=20251120 node scripts/bundle-engine.mjs   (pin a python-build-standalone release)

import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const engineSrc = join(root, 'services', 'ai-engine');
const out = join(root, 'apps', 'desktop', 'build');
const win = process.platform === 'win32';
const platDir = `${process.platform}-${process.arch}`;
const triple = {
  'linux-x64': 'x86_64-unknown-linux-gnu',
  'win32-x64': 'x86_64-pc-windows-msvc',
  'darwin-arm64': 'aarch64-apple-darwin',
  'darwin-x64': 'x86_64-apple-darwin',
}[platDir];
if (!triple) throw new Error(`Unsupported platform ${platDir}`);

async function getJson(url) {
  const r = await fetch(url, { headers: { 'User-Agent': 'ovi-build', Accept: 'application/vnd.github+json' } });
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

async function download(url, dest) {
  const r = await fetch(url, { headers: { 'User-Agent': 'ovi-build' } });
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  writeFileSync(dest, Buffer.from(await r.arrayBuffer()));
}

const sha256 = (file) => createHash('sha256').update(readFileSync(file)).digest('hex');
const run = (cmd, args, cwd) => execFileSync(cmd, args, { cwd, stdio: 'inherit' });

rmSync(out, { recursive: true, force: true });
mkdirSync(join(out, 'engine'), { recursive: true });

// 1. Python runtime
const api = 'https://api.github.com/repos/astral-sh/python-build-standalone/releases';
const release = await getJson(process.env.PBS_TAG ? `${api}/tags/${process.env.PBS_TAG}` : `${api}/latest`);
const pattern = new RegExp(`^cpython-3\\.12\\.\\d+\\+\\d+-${triple}-install_only\\.tar\\.gz$`);
const asset = release.assets.find((a) => pattern.test(a.name));
if (!asset) throw new Error(`No CPython 3.12 install_only build for ${triple} in release ${release.tag_name}`);
const sums = release.assets.find((a) => a.name === 'SHA256SUMS');
const cache = join(tmpdir(), 'ovi-pbs');
mkdirSync(cache, { recursive: true });
const tarball = join(cache, asset.name);
if (!existsSync(tarball)) {
  console.log(`Downloading ${asset.name} (${release.tag_name})`);
  await download(asset.browser_download_url, tarball);
}
if (sums) {
  const sumsFile = join(cache, `SHA256SUMS-${release.tag_name}`);
  await download(sums.browser_download_url, sumsFile);
  const line = readFileSync(sumsFile, 'utf8').split('\n').find((l) => l.trim().endsWith(asset.name));
  if (!line || line.split(/\s+/)[0] !== sha256(tarball)) throw new Error(`SHA-256 mismatch for ${asset.name}`);
  console.log('SHA-256 verified');
} else {
  console.warn('Release has no SHA256SUMS; relying on GitHub TLS only');
}
run('tar', ['-xzf', tarball, '-C', join(out, 'engine')]); // creates engine/python/
const python = win ? join(out, 'engine', 'python', 'python.exe') : join(out, 'engine', 'python', 'bin', 'python3');

// 2. Locked runtime dependencies
const req = join(cache, 'requirements.txt');
run('uv', ['export', '--frozen', '--no-dev', '--no-hashes', '--no-emit-project', '-o', req], engineSrc);
run('uv', ['pip', 'install', '--python', python, '--no-cache', '-r', req], engineSrc);

// 3. Engine source
cpSync(join(engineSrc, 'app'), join(out, 'engine', 'app'), {
  recursive: true,
  filter: (p) => !p.includes('__pycache__') && !p.endsWith('.pyc'),
});
cpSync(join(engineSrc, 'alembic.ini'), join(out, 'engine', 'alembic.ini'));

// 4. FFmpeg
const ffSrc = join(root, 'vendor', 'ffmpeg', platDir);
if (!existsSync(ffSrc)) throw new Error(`Missing ${ffSrc}: run node scripts/fetch-ffmpeg.mjs first`);
cpSync(ffSrc, join(out, 'ffmpeg'), { recursive: true });

// 5. Licences
mkdirSync(join(out, 'licences'), { recursive: true });
cpSync(join(root, 'docs', 'third-party-licences.md'), join(out, 'licences', 'third-party-licences.md'));
for (const f of ['LICENSE.txt', 'SOURCE.txt']) {
  if (existsSync(join(ffSrc, f))) cpSync(join(ffSrc, f), join(out, 'licences', `ffmpeg-${f}`));
}
writeFileSync(
  join(out, 'licences', 'python-runtime.txt'),
  `CPython ${asset.name} from python-build-standalone ${release.tag_name} (PSF-2.0; build scripts MPL-2.0/MIT).\n`,
);

// 6. Smoke import: the bundled runtime can load the engine and its native deps.
run(python, ['-c', 'import app.main, faster_whisper, onnxruntime, sherpa_onnx, llama_cpp, fpdf; print("engine bundle OK")'], join(out, 'engine'));
console.log(`Bundle ready in ${out}`);
