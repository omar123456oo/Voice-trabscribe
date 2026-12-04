#!/usr/bin/env node
// Run the end-to-end suite with networking disabled.
// Linux: a new user + network namespace has only a loopback interface, so no other machine can
// be reached. The outer namespace maps us to root so loopback can be brought up (Playwright
// drives Electron over a localhost debugging port). A nested user namespace maps back to our own
// uid, because Chromium refuses to run as root with its sandbox enabled. Windows: see DEVELOPMENT_GUIDE.md (manual procedure).
import { spawnSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const desktop = join(root, 'apps', 'desktop');

if (process.platform !== 'linux') {
  console.error('Automated offline run is Linux-only. On Windows follow DEVELOPMENT_GUIDE.md section 6.');
  process.exit(2);
}

const NS = ['-rn'];
const uid = process.getuid();
const gid = process.getgid();
const probe = spawnSync('unshare', [...NS, 'sh', '-c', 'ip link set lo up && ip -o link'], {
  encoding: 'utf8',
});
if (probe.status !== 0) {
  console.error('unshare failed (user namespaces disabled?):', probe.stderr.trim());
  process.exit(2);
}
const links = probe.stdout.trim().split('\n').filter(Boolean);
console.log('network interfaces inside the namespace:\n' + links.join('\n'));
if (links.length === 0 || links.some((l) => !/^\d+: lo:/.test(l))) {
  console.error('namespace still has network access; refusing to run');
  process.exit(2);
}

const args = process.argv.slice(2).map((a) => `'${a.replace(/'/g, "'\\''")}'`).join(' ');
const r = spawnSync('unshare', [...NS, 'sh', '-c', `ip link set lo up && unshare -U --map-user=${uid} --map-group=${gid} npx playwright test ${args}`], {
  cwd: desktop,
  stdio: 'inherit',
  env: { ...process.env, OVI_OFFLINE_RUN: '1' },
});
process.exit(r.status ?? 1);
