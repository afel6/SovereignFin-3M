// Runs before `npm run test:dist`: with no built page there is nothing to check, so it stops with one line.
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { PAGE } from './postbuild.mjs';

// The built page's path, the one postbuild.mjs writes.
export { PAGE };
export const MISSING = 'test:dist: dist/index.html is missing; run npm run build first.';

/** The line to print when `page` does not exist, else null. */
export function missingPage(page = PAGE) {
  return existsSync(page) ? null : MISSING;
}

/** Writes the line to `stderr` and returns 1 when `page` is missing; returns 0 when it is there. */
export function main(page = PAGE, stderr = process.stderr) {
  const line = missingPage(page);
  if (line === null) return 0;
  stderr.write(`${line}\n`);
  return 1;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  process.exitCode = main();
}
