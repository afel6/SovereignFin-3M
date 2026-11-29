// @vitest-environment node
// The built page must be a fragment the Artifact host accepts: no document tags, only allowed hosts, tokens present.
import { readFileSync, statSync } from 'node:fs';
import { URL as NodeURL } from 'node:url';
import { describe, expect, it } from 'vitest';
import { FORBIDDEN, PAGE } from './postbuild.mjs';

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
