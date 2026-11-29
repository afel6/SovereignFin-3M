// Checks that the build does not read its own output: deletes dist/index.html, builds, then builds again on top of
// that page, and compares the two pages by sha256. Prints one line and exits 1 when they differ or a build fails.
// It leaves the from-empty page in dist/index.html, so a passing run is also the page to commit.
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync, rmSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const WEB = fileURLToPath(new URL('..', import.meta.url));
const PAGE = fileURLToPath(new URL('../dist/index.html', import.meta.url));

function build() {
  // One command string, no args array: npm is npm.cmd on Windows, which needs a shell, and a shell with args warns (DEP0190).
  const run = spawnSync('npm run build', { cwd: WEB, stdio: ['ignore', 'ignore', 'inherit'], shell: true });
  if (run.status !== 0) throw new Error(`rebuild-check: npm run build failed (exit ${run.status ?? run.signal})`);
  return createHash('sha256').update(readFileSync(PAGE)).digest('hex');
}

export function main() {
  try {
    rmSync(PAGE, { force: true });
    const fromEmpty = build();
    const onTop = build();
    if (fromEmpty !== onTop) {
      process.stderr.write(`rebuild-check: a rebuild on top of the page differs from a build into an empty dist (${fromEmpty.slice(0, 8)} then ${onTop.slice(0, 8)})\n`);
      return 1;
    }
    process.stdout.write(`rebuild-check: from-empty build and rebuild agree, sha256 ${fromEmpty}\n`);
    return 0;
  } catch (err) {
    const message = err instanceof Error && err.message.startsWith('rebuild-check:') ? err.message : 'rebuild-check: failed';
    process.stderr.write(`${message.split('\n')[0]}\n`);
    return 1;
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  process.exitCode = main();
}
