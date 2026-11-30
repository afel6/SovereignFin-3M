// Reads a file of the app from disk: vitest hands CSS imports over empty, so a test that checks a stylesheet reads it
// here. The path is relative to frontend/web and resolved from this file, so a run from any folder finds it. The
// page's types have no Node, so fs and url are typed here.
type Fs = { readFileSync: (path: string, encoding: 'utf8') => string };
type Url = { fileURLToPath: (href: string) => string };

const fs = (await import('node:fs' as string)) as Fs;
const url = (await import('node:url' as string)) as Url;
// Read into a name first: Vite rewrites `new URL('<literal>', import.meta.url)` into a served asset URL.
const HERE = import.meta.url;
const ROOT = new URL('../../', HERE).href;

/** The text of `path` (relative to frontend/web, e.g. "src/styles/app.css"). */
export function readSource(path: string): string {
  return fs.readFileSync(url.fileURLToPath(new URL(path, ROOT).href), 'utf8');
}
