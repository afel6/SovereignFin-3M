// The built page must be a fragment the Artifact host accepts: no document tags, only allowed hosts, tokens present.
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { URL as NodeURL } from 'node:url';
import { afterEach, describe, expect, it, vi } from 'vitest';

// The test runner's module loader and jsdom's URL class both break postbuild.mjs's import.meta.url use,
// so its source runs as a plain Node module with Node's URL, from the same file location.
async function loadPostbuild() {
  const file = new NodeURL('./postbuild.mjs', import.meta.url);
  const source = readFileSync(file, 'utf8').replaceAll('import.meta.url', JSON.stringify(file.href));
  const jsdomUrl = Object.getOwnPropertyDescriptor(globalThis, 'URL');
  Object.defineProperty(globalThis, 'URL', { value: NodeURL, configurable: true, writable: true });
  try {
    return await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
  } finally {
    Object.defineProperty(globalThis, 'URL', jsdomUrl);
  }
}
const { escapeControls, escapeScript, FORBIDDEN, main, PAGE, toFragment } = await loadPostbuild();

const MAX_BYTES = 6_000_000;
const ALLOWED_HOSTS = ['fonts.googleapis.com', 'fonts.gstatic.com'];

const page = readFileSync(PAGE, 'utf8');
const scriptAt = page.indexOf('<script');
const scriptEnd = page.lastIndexOf('</script>') + '</script>'.length;
const script = page.slice(scriptAt, scriptEnd);
const markup = page.slice(0, scriptAt) + page.slice(scriptEnd);
const style = /<style[^>]*>([\s\S]*?)<\/style>/.exec(markup)?.[1] ?? '';
const markupNoStyle = markup.replace(/<style[^>]*>[\s\S]*?<\/style>/, '');

function badUrls(urls) {
  return urls.filter((u) => {
    if (u.startsWith('#') || u.startsWith('data:')) return false;
    try {
      const url = new URL(u.startsWith('//') ? `https:${u}` : u);
      return !(url.protocol === 'https:' && ALLOWED_HOSTS.includes(url.hostname));
    } catch {
      return true;
    }
  });
}

describe('dist/index.html', () => {
  it('is under the size limit', () => {
    expect(statSync(PAGE).size).toBeLessThan(MAX_BYTES);
  });

  it('holds no document-level tag anywhere, library strings included', () => {
    for (const re of FORBIDDEN) expect(page, String(re)).not.toMatch(re);
  });

  it('starts with a non-empty title and carries the viewport-fit meta', () => {
    expect(page).toMatch(/^<title>\s*\S[^<]*<\/title>/);
    expect(page).toContain('<meta name="claude:viewport-fit-sides" content="cover"');
  });

  it('loads nothing from a host other than the font hosts', () => {
    const attrs = [...markupNoStyle.matchAll(/\b(?:src|href)\s*=\s*["']([^"']*)["']/gi)].map((m) => m[1]);
    const css = [...style.matchAll(/url\(\s*["']?([^"')]+)["']?\s*\)/gi)].map((m) => m[1]);
    const imports = [...style.matchAll(/@import\s+(?:url\(\s*)?["']?([^"');\s]+)/gi)].map((m) => m[1]);
    expect(badUrls([...attrs, ...css, ...imports])).toEqual([]);
  });

  it('has no iframe, object, embed or form outside the script', () => {
    expect(markup).not.toMatch(/<(iframe|object|embed|form)\b/i);
  });

  it('holds the light tokens on bare :root and both dark blocks', () => {
    expect(style).toMatch(/:root\s*\{[^}]*--bg:\s*#F2F4F7/i);
    expect(style).toMatch(/prefers-color-scheme:\s*dark/);
    const dark = /\[data-theme=["']?dark["']?\][^{]*\{[^}]*--bg:\s*#0D1520/i;
    expect(style).toMatch(dark);
  });

  it('holds no NUL and no other C0 control byte but tab, LF and CR (browsers turn NUL into U+FFFD)', () => {
    const bytes = readFileSync(PAGE);
    const bad = [];
    for (let i = 0; i < bytes.length; i += 1) {
      const b = bytes[i];
      if (b < 0x20 && b !== 0x09 && b !== 0x0a && b !== 0x0d) bad.push(`0x${b.toString(16)} at ${i}`);
    }
    expect(bad).toEqual([]);
  });

  it('has exactly one inline module script and the root div', () => {
    expect(script.startsWith('<script type="module"')).toBe(true);
    expect(markup).not.toMatch(/<script\b/i);
    expect(markup.match(/<div id="root"><\/div>/g)).toHaveLength(1);
  });
});

describe('Tailwind source scan', () => {
  const css = new NodeURL('../src/styles/index.css', import.meta.url);
  const left = [...readFileSync(css, 'utf8').matchAll(/@source\s+not\s+"([^"]+)"\s*;/g)].map((m) => new NodeURL(`${m[1]}/`, css).href);

  it('leaves dist out, so a rebuild on top of the page equals a build into an empty dist', () => {
    expect(left).toContain(new NodeURL('../dist/', import.meta.url).href);
  });

  it('leaves the coverage report out, so a build after a coverage run equals a clean build', () => {
    expect(left).toContain(new NodeURL('../coverage/', import.meta.url).href);
  });
});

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
