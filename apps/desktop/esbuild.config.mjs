import { build } from 'esbuild';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const common = {
  bundle: true,
  platform: 'node',
  format: 'cjs',
  target: 'node22',
  sourcemap: true,
  external: ['electron'],
  alias: {
    '@ovi/shared-contracts/allowlist': resolve(here, '../../packages/shared-contracts/src/allowlist.ts'),
    '@ovi/shared-contracts': resolve(here, '../../packages/shared-contracts/src/index.ts'),
  },
  logLevel: 'info',
};

await build({ ...common, entryPoints: [resolve(here, 'src/main/main.ts')], outfile: resolve(here, 'dist/main/main.js') });
// Sandboxed preloads cannot require local modules: bundle everything into one file.
await build({ ...common, entryPoints: [resolve(here, 'src/preload/preload.ts')], outfile: resolve(here, 'dist/preload/preload.js') });
