import { cpSync, existsSync, mkdirSync, rmSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execSync } from 'node:child_process';

const here = dirname(fileURLToPath(import.meta.url));
const extensionRoot = resolve(here, '..');
const repoRoot = resolve(extensionRoot, '..');
const outDir = join(repoRoot, 'extension-dist');

rmSync(outDir, { recursive: true, force: true });
mkdirSync(outDir, { recursive: true });
cpSync(extensionRoot, outDir, {
  recursive: true,
  filter: (source) => {
    return !source.includes(`${extensionRoot}/scripts`) && !source.endsWith('package.json');
  },
});

const zipPath = join(repoRoot, 'extension-dist.zip');
if (existsSync(zipPath)) {
  rmSync(zipPath, { force: true });
}

try {
  execSync(`cd "${outDir}" && zip -rq "${zipPath}" .`, { stdio: 'inherit' });
} catch (error) {
  console.warn('Zip step skipped or failed. The unpacked extension is still available in extension-dist/.');
}

console.log(`Extension build ready at ${outDir}`);
