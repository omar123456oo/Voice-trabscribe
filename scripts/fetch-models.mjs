#!/usr/bin/env node
// Download public, ungated model files for development use (ASR, VAD, noise-suppression,
// diarization). There is no published checksums file for any of these sources, so this
// script computes each file's SHA-256 itself from the downloaded bytes and records it in a
// manifest.json that later install/verify steps check against.
//
// ASR output:         vendor/models/asr/whisper-<key>/{config.json,model.bin,tokenizer.json,vocabulary.*,manifest.json}
// VAD output:         vendor/models/vad/<key>-<version>/{<file>.onnx,manifest.json}
// Denoise output:     vendor/models/denoise/<key>-<version>/{enc.onnx,erb_dec.onnx,df_dec.onnx,config.ini,manifest.json}
// Diarization output: vendor/models/diarization/segmentation-<version>/{model.onnx,manifest.json}
//                      vendor/models/diarization/embedding-<version>/{<file>.onnx,manifest.json}
//
// Usage:
//   node scripts/fetch-models.mjs --model small                        (kind defaults to asr)
//   node scripts/fetch-models.mjs --kind vad
//   node scripts/fetch-models.mjs --kind denoise
//   node scripts/fetch-models.mjs --kind diarization                   (fetches both segmentation and embedding)
//   node scripts/fetch-models.mjs --kind diarization --model pyannote-segmentation
//   node scripts/fetch-models.mjs --kind llm
//
// This is a developer convenience only - the shipped app never runs this script. It
// only reads local model packages that were already fetched and verified this way.
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const SUPPORTED_KINDS = ['asr', 'vad', 'denoise', 'diarization', 'llm'];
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

// Sources for the non-ASR kinds added in Phase 4 Task 1. Every URL below was verified with
// `curl -sI -L -o /dev/null -w '%{http_code}\n' <url>` (200) before being written here -- see
// the Phase 4 Task 1 ledger. Candidates that 404'd were replaced with the real asset found via
// the GitHub releases/contents API, never guessed.
//
// Ledger ruling: the plan's denoise candidate (a `releases/download/<tag>/...` URL) does not
// exist -- `DeepFilterNet3_onnx.tar.gz` is not attached to any Rikorose/DeepFilterNet release
// (checked every release's asset list; none contain an .onnx asset). The real file is checked
// into the repo at `models/DeepFilterNet3_onnx.tar.gz` and is served, public and ungated, via
// raw.githubusercontent.com. Substituted below (verified 200).
const SOURCES = {
  vad: {
    silero: {
      url: 'https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx',
      licence: 'MIT',
      fileName: 'silero_vad.onnx',
    },
  },
  denoise: {
    deepfilternet3: {
      url: 'https://raw.githubusercontent.com/Rikorose/DeepFilterNet/main/models/DeepFilterNet3_onnx.tar.gz',
      licence: 'MIT',
      tarball: true,
      wanted: ['enc.onnx', 'erb_dec.onnx', 'df_dec.onnx', 'config.ini'],
    },
  },
  diarization: {
    'pyannote-segmentation': {
      url: 'https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2',
      licence: 'MIT',
      tarball: true,
      wanted: ['model.onnx'],
      folderName: 'segmentation',
    },
    '3dspeaker-embedding': {
      url: 'https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx',
      licence: 'Apache-2.0',
      fileName: '3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx',
      folderName: 'embedding',
    },
  },
  // Phase 5: official Qwen GGUF (Apache-2.0), public and ungated on Hugging Face (verified 200, 1.83 GB).
  llm: {
    'qwen3-1.7b': {
      url: 'https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q8_0.gguf',
      licence: 'Apache-2.0',
      fileName: 'Qwen3-1.7B-Q8_0.gguf',
    },
  },
};

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
if (process.argv.includes('--help') || process.argv.includes('-h')) {
  console.log('Usage: node scripts/fetch-models.mjs [--kind asr|vad|denoise|diarization] [--model <key>]');
  console.log('Downloads a public, ungated model from its verified source, computes each file\'s');
  console.log('SHA-256 and writes vendor/models/<kind>/<name>-<version>/manifest.json.');
  console.log('  --kind asr (default): --model one of ' + CATALOG_KEYS.join(', '));
  console.log('  --kind vad: fetches the Silero VAD model (--model not needed)');
  console.log('  --kind denoise: fetches the DeepFilterNet3 ONNX graphs (--model not needed)');
  console.log('  --kind diarization: fetches segmentation + embedding models; --model restricts to one');
  console.log('  --kind llm: fetches the Qwen3-1.7B GGUF used for topic titles and summaries');
  process.exit(0);
}

function flagValue(name) {
  const idx = process.argv.indexOf(name);
  return idx > 0 ? process.argv[idx + 1] : undefined;
}

const kind = flagValue('--kind') ?? 'asr';
if (!SUPPORTED_KINDS.includes(kind)) {
  console.error(`Unsupported --kind "${kind}". Use one of: ${SUPPORTED_KINDS.join(', ')}.`);
  process.exit(2);
}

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

async function fetchAsr(key) {
  if (!key || !CATALOG_KEYS.includes(key)) {
    console.error(`Unsupported or missing --model "${key}". Use one of: ${CATALOG_KEYS.join(', ')}.`);
    process.exit(2);
  }

  const repo = REPOS[key];
  const base = `https://huggingface.co/${repo}/resolve/main`;
  const outDir = join(root, 'vendor', 'models', 'asr', `whisper-${key}`);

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
}

async function fetchSingleFile(kind, key, def) {
  console.log(`Downloading ${def.url}`);
  const bytes = await download(def.url);
  const sha256 = createHash('sha256').update(bytes).digest('hex');
  const version = sha256.slice(0, 10);
  const folderName = def.folderName ?? key;
  const outDir = join(root, 'vendor', 'models', kind, `${folderName}-${version}`);
  mkdirSync(outDir, { recursive: true });
  writeFileSync(join(outDir, def.fileName), bytes);

  const manifest = {
    id: `${kind}-${key}`,
    kind,
    name: key,
    version,
    licence: def.licence,
    files: [{ name: def.fileName, sha256, sizeBytes: bytes.length }],
  };
  writeFileSync(join(outDir, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);
  console.log(`  sha256 ${sha256} (${bytes.length} bytes)`);
  console.log(`Model installed in ${outDir}`);
}

async function fetchTarball(kind, key, def) {
  console.log(`Downloading ${def.url}`);
  const archive = await download(def.url);

  const work = mkdtempSync(join(tmpdir(), 'ovi-model-'));
  try {
    const archivePath = join(work, 'archive');
    writeFileSync(archivePath, archive);
    const extractDir = join(work, 'x');
    mkdirSync(extractDir);
    // `tar -xf` auto-detects gzip/bzip2 compression -- same precedent as fetch-ffmpeg.mjs,
    // which shells out to the system `tar` rather than adding a new npm dependency.
    const r = spawnSync('tar', ['-xf', archivePath, '-C', extractDir], { stdio: 'inherit' });
    if (r.status !== 0) throw new Error(`extraction failed for ${def.url}`);

    const hashed = def.wanted.map((name) => {
      const src = findFile(extractDir, name);
      if (!src) throw new Error(`${name} not found in archive from ${def.url}`);
      const bytes = readFileSync(src);
      const sha256 = createHash('sha256').update(bytes).digest('hex');
      return { name, sha256, sizeBytes: bytes.length, bytes };
    });

    // No per-file version is published by any of these sources, so derive a stable,
    // content-addressed version the same way install.py derives a missing top-level
    // package hash: sha256 of the sorted "name:sha256" list, truncated to 10 hex chars.
    const versionSeed = hashed.map((f) => `${f.name}:${f.sha256}`).sort().join('');
    const version = createHash('sha256').update(versionSeed).digest('hex').slice(0, 10);

    const folderName = def.folderName ?? key;
    const outDir = join(root, 'vendor', 'models', kind, `${folderName}-${version}`);
    mkdirSync(outDir, { recursive: true });

    const manifestFiles = [];
    for (const f of hashed) {
      writeFileSync(join(outDir, f.name), f.bytes);
      manifestFiles.push({ name: f.name, sha256: f.sha256, sizeBytes: f.sizeBytes });
      console.log(`  ${f.name} sha256 ${f.sha256} (${f.sizeBytes} bytes)`);
    }

    const manifest = {
      id: `${kind}-${key}`,
      kind,
      name: key,
      version,
      licence: def.licence,
      files: manifestFiles,
    };
    writeFileSync(join(outDir, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);
    console.log(`Model installed in ${outDir}`);
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}

async function fetchNonAsr(kind) {
  const defs = SOURCES[kind];
  const keys = Object.keys(defs);
  const requestedModel = flagValue('--model');
  let selected = keys;
  if (requestedModel) {
    if (!keys.includes(requestedModel)) {
      console.error(`Unsupported --model "${requestedModel}" for --kind ${kind}. Use one of: ${keys.join(', ')}.`);
      process.exit(2);
    }
    selected = [requestedModel];
  }
  for (const key of selected) {
    const def = defs[key];
    if (def.tarball) {
      await fetchTarball(kind, key, def);
    } else {
      await fetchSingleFile(kind, key, def);
    }
  }
}

if (kind === 'asr') {
  await fetchAsr(flagValue('--model'));
} else {
  await fetchNonAsr(kind);
}
