// @vitest-environment node
// The rebuild check runs with its builds, page reads and deletes faked, so no test touches the committed page.
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { readFileSync, rmSync } from 'node:fs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { main } from './rebuild-check.mjs';

vi.mock('node:child_process', () => ({ spawnSync: vi.fn() }));
vi.mock('node:fs', () => ({ readFileSync: vi.fn(), rmSync: vi.fn() }));

const BUILT = { status: 0, signal: null };
const osError = (code) => Object.assign(new Error(`${code}: operation failed`), { code });
const sha = (text) => createHash('sha256').update(Buffer.from(text)).digest('hex');

let out;
let err;
beforeEach(() => {
  out = vi.spyOn(process.stdout, 'write').mockImplementation(() => true);
  err = vi.spyOn(process.stderr, 'write').mockImplementation(() => true);
  vi.mocked(spawnSync).mockReturnValue(BUILT);
  vi.mocked(readFileSync).mockReturnValue(Buffer.from('page'));
  vi.mocked(rmSync).mockReturnValue(undefined);
});
afterEach(() => { vi.resetAllMocks(); vi.restoreAllMocks(); });

const printed = (spy) => spy.mock.calls.map((c) => String(c[0])).join('');

describe('rebuild-check', () => {
  it('deletes the page, builds twice and passes when both builds give the same bytes', () => {
    expect(main()).toBe(0);
    expect(vi.mocked(rmSync).mock.calls[0][0].replaceAll('\\', '/')).toMatch(/\/dist\/index\.html$/);
    expect(vi.mocked(rmSync).mock.calls[0][1]).toEqual({ force: true });
    expect(vi.mocked(spawnSync)).toHaveBeenCalledTimes(2);
    expect(printed(out)).toBe(`rebuild-check: from-empty build and rebuild agree, sha256 ${sha('page')}\n`);
    expect(printed(err)).toBe('');
  });

  it('fails with both short hashes when the rebuild differs from the build into an empty dist', () => {
    vi.mocked(readFileSync).mockReturnValueOnce(Buffer.from('a')).mockReturnValueOnce(Buffer.from('b'));
    expect(main()).toBe(1);
    const line = printed(err);
    expect(line).toContain(sha('a').slice(0, 8));
    expect(line).toContain(sha('b').slice(0, 8));
    expect(line.split('\n')).toHaveLength(2);
  });

  it('names the exit code of a build that fails', () => {
    vi.mocked(spawnSync).mockReturnValue({ status: 2, signal: null });
    expect(main()).toBe(1);
    expect(printed(err)).toBe('rebuild-check: npm run build failed (exit 2)\n');
  });

  it('names the signal that stopped a build', () => {
    vi.mocked(spawnSync).mockReturnValue({ status: null, signal: 'SIGTERM' });
    expect(main()).toBe(1);
    expect(printed(err)).toBe('rebuild-check: npm run build failed (signal SIGTERM)\n');
  });

  it('names the OS error of a build that could not start', () => {
    vi.mocked(spawnSync).mockReturnValue({ status: null, signal: null, error: osError('ENOENT') });
    expect(main()).toBe(1);
    expect(printed(err)).toBe('rebuild-check: npm run build could not start (ENOENT)\n');
  });

  it('names the OS error of a page it cannot read', () => {
    vi.mocked(readFileSync).mockImplementation(() => { throw osError('ENOENT'); });
    expect(main()).toBe(1);
    expect(printed(err)).toBe('rebuild-check: cannot read dist/index.html (ENOENT)\n');
  });

  it('names the OS error of a page it cannot delete, and builds nothing', () => {
    vi.mocked(rmSync).mockImplementation(() => { throw osError('EISDIR'); });
    expect(main()).toBe(1);
    expect(printed(err)).toBe('rebuild-check: cannot delete dist/index.html (EISDIR)\n');
    expect(vi.mocked(spawnSync)).not.toHaveBeenCalled();
  });
});
