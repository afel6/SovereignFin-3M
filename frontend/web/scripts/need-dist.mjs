// Runs before `npm run test:dist`: with no built page there is nothing to check, so it stops with one line.
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

export const PAGE = fileURLToPath(new URL('../dist/index.html', import.meta.url));
export const MISSING = 'test:dist: dist/index.html is missing; run npm run build first.';

/** The line to print when `page` does not exist, else null. */
export function missingPage(page = PAGE) {
  return existsSync(page) ? null : MISSING;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const line = missingPage();
  if (line !== null) {
    process.stderr.write(`${line}\n`);
    process.exitCode = 1;
  }
}
