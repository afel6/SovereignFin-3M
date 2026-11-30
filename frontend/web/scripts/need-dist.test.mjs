// @vitest-environment node
// The check before `npm run test:dist`: one line when the built page is missing, nothing when it is there.
import { spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, describe, expect, it } from 'vitest';
import { main, MISSING, missingPage, PAGE } from './need-dist.mjs';

const made = [];
afterEach(() => { for (const dir of made.splice(0)) rmSync(dir, { recursive: true, force: true }); });

function tempDir() {
  const dir = mkdtempSync(join(tmpdir(), 'need-dist-'));
  made.push(dir);
  return dir;
}

describe('need-dist', () => {
  it('names dist/index.html and says to run npm run build first, in one line', () => {
    expect(missingPage(join(tempDir(), 'index.html'))).toBe(MISSING);
    expect(MISSING).toContain('dist/index.html');
    expect(MISSING).toContain('run npm run build first');
    expect(MISSING).not.toContain('\n');
  });

  it('says nothing when the page is there', () => {
    const page = join(tempDir(), 'index.html');
    writeFileSync(page, '<title>x</title>');
    expect(missingPage(page)).toBeNull();
  });

  it('checks the built page of this app by default', () => {
    expect(PAGE.replaceAll('\\', '/')).toMatch(/frontend\/web\/dist\/index\.html$/);
  });

  it('writes that one line to stderr and returns 1 when the page is missing', () => {
    const written = [];
    expect(main(join(tempDir(), 'index.html'), { write: (text) => written.push(text) })).toBe(1);
    expect(written).toEqual([`${MISSING}\n`]);
  });

  it('writes nothing and returns 0 when the page is there', () => {
    const page = join(tempDir(), 'index.html');
    writeFileSync(page, '<title>x</title>');
    const written = [];
    expect(main(page, { write: (text) => written.push(text) })).toBe(0);
    expect(written).toEqual([]);
  });

  it('exits 1 with that one line when run with no built page, and 0 when there is one', () => {
    const script = fileURLToPath(new URL('./need-dist.mjs', import.meta.url));
    const run = spawnSync(process.execPath, [script], { encoding: 'utf8' });
    if (missingPage() === null) {
      expect(run.status).toBe(0);
      expect(run.stderr).toBe('');
    } else {
      expect(run.status).toBe(1);
      expect(run.stderr).toBe(`${MISSING}\n`);
    }
  });
});
