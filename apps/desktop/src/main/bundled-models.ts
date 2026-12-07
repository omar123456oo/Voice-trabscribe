import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join } from 'node:path';

/**
 * Portable copies: a `models` folder next to the application (the AppImage file, or the folder of the
 * Windows executable) holds model packages (`<kind>/<package>/manifest.json`). On start, every package
 * not installed yet is installed from there, so a copied folder works on a new computer without any
 * manual model installation. Nothing is downloaded; packages are verified by the engine as usual.
 */
export function bundledModelsDir(env: NodeJS.ProcessEnv, execPath: string): string | null {
  const base = env.APPIMAGE ? dirname(env.APPIMAGE) : env.PORTABLE_EXECUTABLE_DIR ?? dirname(execPath);
  const dir = join(base, 'models');
  return existsSync(dir) && statSync(dir).isDirectory() ? dir : null;
}

export interface BundledPackage {
  path: string;
  kind: string;
  name: string;
}

export function listBundledPackages(dir: string): BundledPackage[] {
  const out: BundledPackage[] = [];
  for (const kind of readdirSync(dir)) {
    const kindDir = join(dir, kind);
    if (!statSync(kindDir).isDirectory()) continue;
    for (const pkg of readdirSync(kindDir)) {
      const manifest = join(kindDir, pkg, 'manifest.json');
      if (!existsSync(manifest)) continue;
      try {
        const m = JSON.parse(readFileSync(manifest, 'utf8')) as { kind?: string; name?: string };
        if (m.kind && m.name) out.push({ path: join(kindDir, pkg), kind: m.kind, name: m.name });
      } catch {
        // an unreadable manifest is skipped; the user can still install that package by hand
      }
    }
  }
  return out;
}

interface EngineCaller {
  call<T = unknown>(method: string, params?: unknown, opts?: { timeoutMs?: number }): Promise<T>;
}

/** Install every bundled package that is not installed yet. Returns the names installed. */
export async function installBundledModels(
  client: EngineCaller,
  dir: string,
  log: { info(m: string): void; warn(m: string): void },
): Promise<string[]> {
  const installed = await client.call<{ kind: string; name: string }[]>('models.list', {});
  const have = new Set(installed.map((m) => `${m.kind}/${m.name}`));
  const done: string[] = [];
  for (const pkg of listBundledPackages(dir)) {
    if (have.has(`${pkg.kind}/${pkg.name}`)) continue;
    try {
      log.info(`installing bundled model ${pkg.kind}/${pkg.name} from ${pkg.path}`);
      await client.call('models.install', { path: pkg.path }, { timeoutMs: 15 * 60 * 1000 });
      done.push(pkg.name);
    } catch (e) {
      log.warn(`bundled model ${pkg.kind}/${pkg.name} failed to install: ${String(e)}`);
    }
  }
  return done;
}
