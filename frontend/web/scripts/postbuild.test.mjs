// @vitest-environment node
// postbuild.mjs turns Vite's single-file output into the page fragment; these checks need no built page.
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { escapeControls, escapeScript, FORBIDDEN, main, toFragment } from './postbuild.mjs';

describe('escapeScript', () => {
  it('turns forbidden document tags inside JS into escaped forms', () => {
    const js = 'a("<body x>");b("</body>");c("<!DOCTYPE html>");d("<head>");e("<html lang>")';
    expect(escapeScript(js)).toBe(
      'a("\\x3Cbody x>");b("\\x3C/body>");c("\\x3C!DOCTYPE html>");d("\\x3Chead>");e("\\x3Chtml lang>")',
    );
  });

  it('leaves look-alike tags unchanged', () => {
    const js = 'x("<header>","<b>",a<bodyText)';
    expect(escapeScript(js)).toBe(js);
  });
});

describe('escapeControls', () => {
  const NUL = String.fromCharCode(0);
  const cooked = (js) => new Function(`return ${js}`)();

  it('writes a raw NUL in a template literal as the escape \\u0000, keeping its value', () => {
    // The shape the minifier gives sigma's edge key: `${e}<NUL>${t}`.
    const js = '((e,t)=>`${e}' + NUL + '${t}`)("a","b")';
    const out = escapeControls(js);
    expect(out).not.toContain(NUL);
    expect(out).toBe('((e,t)=>`${e}\\u0000${t}`)("a","b")');
    expect(cooked(out)).toBe(`a${NUL}b`);
  });

  it('escapes every other C0 control as \\u00XX and leaves tab, LF and CR as they are', () => {
    const js = `"${String.fromCharCode(1)}${String.fromCharCode(0x1f)}"`;
    expect(escapeControls(js)).toBe('"\\u0001\\u001f"');
    const kept = '`a\tb\nc\rd`';
    expect(escapeControls(kept)).toBe(kept);
  });
});

describe('toFragment', () => {
  const vite = (extra = '', style = '<style rel="stylesheet">:root{--bg:#fff}</style>') =>
    '<!doctype html><html lang="en"><head><meta charset="UTF-8" />' +
    `<title>Name</title><meta name="viewport" content="width=device-width" />${extra}` +
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=X" />' +
    '<script type="module" crossorigin>const s="</body>";</script>' +
    `${style}</head><body><div id="root"></div></body></html>`;

  it('orders title, style, root, script and drops document tags, and declares UTF-8 once right after the title', () => {
    const out = toFragment(vite());
    expect(out.startsWith('<title>Name</title>')).toBe(true);
    expect(out.match(/charset/gi)).toHaveLength(1);
    expect(out.split('\n')[1]).toBe('<meta charset="utf-8">');
    const at = (s) => out.indexOf(s);
    expect(at('<style')).toBeLessThan(at('<div id="root">'));
    expect(at('<div id="root">')).toBeLessThan(at('<script type="module">'));
    for (const re of FORBIDDEN) expect(out).not.toMatch(re);
    expect(out).toContain('\\x3C/body>');
  });

  it('escapes a raw NUL inside the inlined script', () => {
    const out = toFragment(vite().replace('const s="</body>";', 'const s=`a' + String.fromCharCode(0) + 'b`;'));
    expect(out).not.toContain(String.fromCharCode(0));
    expect(out).toContain('const s=`a\\u0000b`;');
  });

  it('throws when the title is missing', () => {
    expect(() => toFragment(vite().replace('<title>Name</title>', ''))).toThrow(/title/);
  });

  it('throws when there are two styles', () => {
    expect(() => toFragment(vite('<style>a{}</style>'))).toThrow(/style/);
  });
});

describe('main', () => {
  const dirs = [];
  afterEach(() => {
    vi.restoreAllMocks();
    for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true });
  });
  const tmpPage = () => {
    const d = mkdtempSync(join(tmpdir(), 'postbuild-test-'));
    dirs.push(d);
    return join(d, 'index.html');
  };
  const run = (path) => {
    const err = vi.spyOn(process.stderr, 'write').mockImplementation(() => true);
    vi.spyOn(process.stdout, 'write').mockImplementation(() => true);
    const code = main(path);
    return { code, lines: err.mock.calls.map((c) => String(c[0])) };
  };

  it('says the page is missing, in one line, when the file does not exist', () => {
    const { code, lines } = run(tmpPage());
    expect(code).toBe(1);
    expect(lines).toEqual(['postbuild: dist/index.html is missing: run vite build first\n']);
  });

  it('names the error code when the path is a directory', () => {
    const path = tmpPage();
    mkdirSync(path);
    const { code, lines } = run(path);
    expect(code).toBe(1);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatch(/^postbuild: cannot read dist\/index\.html \((EISDIR|EACCES|EPERM)\)\n$/);
  });

  it('prints its own message for a page it cannot turn into a fragment', () => {
    const path = tmpPage();
    writeFileSync(path, '<p>no script</p>');
    const { code, lines } = run(path);
    expect(code).toBe(1);
    expect(lines).toEqual(['postbuild: no inlined module script\n']);
  });

  it('reports a write failure with its code', () => {
    const path = tmpPage();
    writeFileSync(
      path,
      '<title>T</title><style>a{}</style><div id="root"></div><script type="module">1</script>',
    );
    chmodSync(path, 0o444);
    const { code, lines } = run(path);
    // Read-only files reject writes on every platform but root-run POSIX shells.
    if (code === 0) return;
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatch(/^postbuild: cannot write dist\/index\.html \(\w+\)\n$/);
    chmodSync(path, 0o644);
  });

  it('rewrites a good page and returns 0', () => {
    const path = tmpPage();
    writeFileSync(
      path,
      '<title>T</title><style>a{}</style><div id="root"></div><script type="module">1</script>',
    );
    expect(run(path)).toMatchObject({ code: 0, lines: [] });
    expect(readFileSync(path, 'utf8')).toContain('<meta charset="utf-8">');
  });
});
