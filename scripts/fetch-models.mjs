#!/usr/bin/env node
// Download a faster-whisper CTranslate2 model (public, ungated, no token/login) for
// development use. There is no published checksums file on Hugging Face for these
// repos, so this script computes each file's SHA-256 itself from the downloaded bytes
// and records it in a manifest.json that later install/verify steps check against.
//
// Output: vendor/models/asr/whisper-<key>/{config.json,model.bin,tokenizer.json,vocabulary.*,manifest.json}
//
// Usage: node scripts/fetch-models.mjs --model small
//
// This is a developer convenience only - the shipped app never runs this script. It
// only reads local model packages that were already fetched and verified this way.
import { createHash } from 'node:crypto';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const CATALOG_KEYS = ['small', 'medium', 'large-v3-turbo', 'large-v3'];

// Hugging Face repo for each catalog key. All are public, ungated, multilingual
// (never a ".en" variant), CTranslate2 conversions of a Whisper checkpoint.
// Systran does not publish a large-v3-turbo conversion, so that key uses deepdml's
// well-known public/ungated/MIT-licensed conversion instead (372k+ downloads at the
// time this script was written). Every other key uses the canonical Systran repo.
const REPOS = {
  small: 'Systran/faster-whisper-small',
  medium: 'Systran/faster-whisper-medium',
  'large-v3-turbo': 'deepdml/faster-whisper-large-v3-turbo-ct2',
  'large-v3': 'Systran/faster-whisper-large-v3',
};

// Base filenames every repo variant ships under one of these alternatives
// (e.g. Systran ships vocabulary.txt for small/medium but vocabulary.json for large-v3).
const WANTED_BASENAMES = [['config.json'], ['model.bin'], ['tokenizer.json'], ['vocabulary.json', 'vocabulary.txt']];

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
if (process.argv.includes('--help') || process.argv.includes('-h')) {
  console.log('Usage: node scripts/fetch-models.mjs --model <small|medium|large-v3-turbo|large-v3>');
  console.log('Downloads a public, ungated faster-whisper CTranslate2 model from Hugging Face,');
  console.log('computes each file\'s SHA-256 and writes vendor/models/asr/whisper-<model>/manifest.json.');
  process.exit(0);
}
const argIdx = process.argv.indexOf('--model');
const key = argIdx > 0 ? process.argv[argIdx + 1] : undefined;
if (!key || !CATALOG_KEYS.includes(key)) {
  console.error(`Unsupported or missing --model "${key}". Use one of: ${CATALOG_KEYS.join(', ')}.`);
  process.exit(2);
}

const repo = REPOS[key];
const base = `https://huggingface.co/${repo}/resolve/main`;
const outDir = join(root, 'vendor', 'models', 'asr', `whisper-${key}`);

async function download(url) {
  const res = await fetch(url, { redirect: 'follow' });
  if (!res.ok) throw new Error(`GET ${url} failed: HTTP ${res.status}`);
  return Buffer.from(await res.arrayBuffer());
}

async function fetchModelInfo() {
  const res = await fetch(`https://huggingface.co/api/models/${repo}`, { redirect: 'follow' });
  if (!res.ok) throw new Error(`GET model info for ${repo} failed: HTTP ${res.status}`);
  return res.json();
}

console.log(`Resolving commit and file list for ${repo}`);
const info = await fetchModelInfo();
if (info.gated) throw new Error(`${repo} is gated; refusing to fetch an account-gated model`);
if (!info.sha) throw new Error(`No commit sha reported for ${repo}`);
const version = info.sha.slice(0, 10);
console.log(`Using commit ${version}`);

const available = new Set((info.siblings ?? []).map((s) => s.rfilename));
const files = [];
for (const alternatives of WANTED_BASENAMES) {
  const found = alternatives.find((name) => available.has(name));
  if (!found) throw new Error(`None of [${alternatives.join(', ')}] found in ${repo} (has: ${[...available].join(', ')})`);
  files.push(found);
}

mkdirSync(outDir, { recursive: true });

const manifestFiles = [];
for (const name of files) {
  console.log(`Downloading ${repo}/${name}`);
  const bytes = await download(`${base}/${name}`);
  const sha256 = createHash('sha256').update(bytes).digest('hex');
  writeFileSync(join(outDir, name), bytes);
  manifestFiles.push({ name, sha256, sizeBytes: bytes.length });
  console.log(`  sha256 ${sha256} (${bytes.length} bytes)`);
}

const manifest = {
  id: `asr-${key}`,
  kind: 'asr',
  name: `whisper-${key}`,
  version,
  licence: 'MIT',
  files: manifestFiles,
};
writeFileSync(join(outDir, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);

console.log(`Model installed in ${outDir}`);
