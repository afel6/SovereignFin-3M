// Declares UTF-8 right after the title (browsers read it within the first 1024 bytes, also from file://).
// Turns Vite's single-file output into an Artifact page fragment: no doctype, html, head or body
// tags (the host wraps the page), the title and style first, then the app root and its script.
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

export const PAGE = fileURLToPath(new URL('../dist/index.html', import.meta.url));

// Document-level tags the page must not contain, anywhere (library strings included).
export const FORBIDDEN = [/<!doctype/i, /<html[\s>]/i, /<\/html>/i, /<head[\s>]/i, /<\/head>/i, /<body[\s>]/i, /<\/body>/i];

export const CHARSET = '<meta charset="utf-8">';

const SCRIPT = /<script type="module"[^>]*>([\s\S]*?)<\/script>/;
const STYLE = /<style[^>]*>[\s\S]*?<\/style>/;

// C0 control characters but tab, LF and CR. The minifier writes a NUL from a library string (sigma's edge key,
// "".concat(a, "\0")) raw into a template literal, and browsers read a raw NUL in the page as U+FFFD.
const CONTROLS = /[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g;
const HEX_DIGITS = 4;

/** Writes each C0 control but tab, LF and CR as its JS escape \u00XX: a raw control can only stand inside a
 * string, template or regular expression literal, where the escape has the same value. */
export function escapeControls(js) {
  return js.replace(CONTROLS, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(HEX_DIGITS, '0')}`);
}

/** Rewrites "<" as the JS escape \x3C before a forbidden tag name inside the inlined script. */
export function escapeScript(js) {
  return js.replace(/<(\/?)(!doctype|html|head|body)(?=[\s>])/gi, '\\x3C$1$2');
}

function one(re, html, what) {
  const all = html.match(new RegExp(re.source, 'g' + re.flags.replace('g', ''))) ?? [];
  if (all.length !== 1) throw new Error(`postbuild: expected one ${what}, found ${all.length}`);
  return all[0];
}

/** Builds the fragment from Vite's html: head tags, style, root, script, in that order. */
export function toFragment(html) {
  const scriptMatch = html.match(SCRIPT);
  if (!scriptMatch) throw new Error('postbuild: no inlined module script');
  const rest = html.replace(scriptMatch[0], '');
  const style = one(STYLE, rest, 'style');
  const shell = rest.replace(style, '');
  const title = one(/<title>[^<]*<\/title>/, shell, 'title');
  const metas = shell.match(/<meta (?!charset)[^>]*>/g) ?? [];
  const links = shell.match(/<link [^>]*>/g) ?? [];
  const root = one(/<div id="root"><\/div>/, shell, 'root');
  const script = `<script type="module">${escapeControls(escapeScript(scriptMatch[1]))}</script>`;
  const page = [title, CHARSET, ...metas, ...links, style, root, script].join('\n') + '\n';
  const left = FORBIDDEN.filter((re) => re.test(page));
  if (left.length) throw new Error(`postbuild: forbidden tag left: ${left.join(', ')}`);
  return page;
}

const READ_CODES = new Set(['EISDIR', 'EACCES', 'EPERM']);

function readPage(page) {
  try {
    return readFileSync(page, 'utf8');
  } catch (err) {
    if (err.code === 'ENOENT') throw new Error('postbuild: dist/index.html is missing: run vite build first');
    if (READ_CODES.has(err.code)) throw new Error(`postbuild: cannot read dist/index.html (${err.code})`);
    throw err;
  }
}

function writePage(page, text) {
  try {
    writeFileSync(page, text, 'utf8');
  } catch (err) {
    throw new Error(`postbuild: cannot write dist/index.html (${err.code ?? 'unknown'})`);
  }
}

/** Rewrites the built page as a fragment; prints one line on stderr and returns 1 on any failure. */
export function main(page = PAGE) {
  try {
    const text = toFragment(readPage(page));
    writePage(page, text);
    process.stdout.write(`postbuild: wrote dist/index.html, ${text.length} characters\n`);
    return 0;
  } catch (err) {
    const message = err instanceof Error && err.message.startsWith('postbuild:') ? err.message : 'postbuild: failed';
    process.stderr.write(`${message.split('\n')[0]}\n`);
    return 1;
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  process.exitCode = main();
}
