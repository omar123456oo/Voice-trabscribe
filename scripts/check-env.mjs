#!/usr/bin/env node
// Development environment check. Cross-platform (Linux, Windows).
// Exit code 1 when a hard requirement is missing.
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { homedir, platform } from 'node:os';
import { join } from 'node:path';

const isWin = platform() === 'win32';

function run(cmd, args) {
  const r = spawnSync(cmd, args, { encoding: 'utf8', shell: false, windowsHide: true });
  if (r.error || r.status !== 0) return null;
  return (r.stdout || r.stderr || '').trim();
}

function findUv() {
  if (run('uv', ['--version'])) return 'uv';
  const candidate = join(homedir(), '.local', 'bin', isWin ? 'uv.exe' : 'uv');
  return existsSync(candidate) ? candidate : null;
}

const results = [];
function report(name, value, required, hint) {
  results.push({ name, ok: Boolean(value), required, value: value || `MISSING${hint ? ` (${hint})` : ''}` });
}

const nodeMajor = Number(process.versions.node.split('.')[0]);
report('node >= 22', nodeMajor >= 22 ? process.versions.node : null, true, `found ${process.versions.node}`);
report('npm', run(isWin ? 'npm.cmd' : 'npm', ['--version']), true);

const uv = findUv();
report('uv', uv ? run(uv, ['--version']) : null, true, 'https://docs.astral.sh/uv/');
const py = uv ? run(uv, ['python', 'find', '3.12']) : null;
report('python 3.12 (via uv)', py, true, 'uv python install 3.12');

const ffmpeg = run('ffmpeg', ['-version']);
report('ffmpeg (needed from Phase 2)', ffmpeg ? ffmpeg.split('\n')[0] : null, false, isWin ? 'install LGPL build' : 'sudo apt install ffmpeg');

const nvsmi = run('nvidia-smi', ['--query-gpu=name,memory.total', '--format=csv,noheader']);
report('NVIDIA driver (optional GPU)', nvsmi, false, 'CPU mode will be used');

let failed = false;
for (const r of results) {
  const mark = r.ok ? 'OK  ' : r.required ? 'FAIL' : 'WARN';
  if (!r.ok && r.required) failed = true;
  console.log(`${mark}  ${r.name.padEnd(32)} ${r.value}`);
}
process.exit(failed ? 1 : 0);
