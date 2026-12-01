// Builds the SWE307 report: docs/report/build/report.html and report.pdf.
//
// Run from anywhere: node docs/report/build_report.mjs [--final]
//
// Sections 01 to 15 are joined in order behind a title page and a table of contents. An
// "<!-- include: <path> -->" line is replaced by that file, its headings moved below the heading
// it sits under. Images are embedded in the HTML; a diagram whose SVG sits beside its PNG is
// embedded as SVG. In a table cell a path or URL may wrap after "/" or "_", while a number, date or
// ID never wraps; a table of 12 or more columns gets a landscape page. A figure whose text would
// print small gets a page of its own, scaled up to fill it. The 5.13 matrix and the 5.14 Reviewed-by
// cells are filled from docs/report/private/team.json, whose values are never printed. A placeholder
// left unfilled stops the build, except {{matrix_approved_on}}, which only warns until --final is
// given. Any "TBD" left in the report's text outside code blocks always stops the build.
// Markdown is rendered with markdown-it from the npx cache and printed to PDF with a Chromium
// from the Playwright or Puppeteer cache (or CHROME_PATH).

import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import { basename, dirname, extname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const REPORT = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(REPORT, "..", "..");
const SECTIONS = join(REPORT, "sections");
const BUILD = join(REPORT, "build");
const PRIVATE = join(REPORT, "private");
const TEAM_FILE = join(PRIVATE, "team.json");
const TEAM_NAME = "docs/report/private/team.json";
const SECTION_COUNT = 15;
const CHROME_TIMEOUT_MS = 300_000;
const TITLE = "SovereignFin-3M: cited answers over 10-K filings and ERP data";
const REPO_URL = "https://github.com/afel6/SovereignFin-3M";
const MATRIX_COLUMNS = [
  ["Student name", "name"],
  ["Student ID", "student_id"],
  ["Course Section", "course_section"],
  ["Role(s)", "roles"],
  ["Report sections written", "report_sections"],
  ["Diagrams produced", "diagrams"],
  ["Code / modules developed", "code"],
  ["Other contributions", "other"],
];
const APPROVED_ON = "matrix_approved_on";
// Wide figures on a landscape page, tall ones on a portrait page of their own with narrower side
// margins; either is scaled to fill its page, so the small text of fishbone, dfd-context, pert and
// architecture prints at 7 pt or more.
const LANDSCAPE = new Set(["component", "deployment", "fishbone", "dfd-context", "pert"]);
const FULL_PAGE = new Set(["sequence-ask", "sequence-redflags", "wbs", "architecture"]);
const NARROW = new Set(["er"]);
const WIDE_TABLE_COLUMNS = 12;
// After "/" or "_" between name characters: a path or URL may wrap there.
const PATH_BREAK = /(?<=[\w.~#-])[/_](?=[\w.~#-])/g;
const MIME = { ".png": "image/png", ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".jpeg": "image/jpeg" };

export class BuildError extends Error {}

const rel = (p) => relative(REPO, p).split(sep).join("/");
/** Whether a path sits inside a folder; on Windows the comparison ignores case, as the file system does. */
const within = (dir, p) => {
  const r = relative(dir, p);
  return r !== "" && !r.startsWith("..") && !isAbsolute(r);
};
const inReport = (p) => within(REPORT, p) && !within(PRIVATE, p);

/** The 15 section files in order; one line naming the gap when a number is missing or doubled. */
export function sectionFiles(names) {
  const byNumber = new Map();
  for (const name of names) {
    const m = /^(\d\d)-.+\.md$/.exec(name);
    if (!m) continue;
    if (byNumber.has(m[1])) throw new BuildError(`sections: more than one file starts with ${m[1]}-`);
    byNumber.set(m[1], name);
  }
  const files = [];
  for (let n = 1; n <= SECTION_COUNT; n += 1) {
    const key = String(n).padStart(2, "0");
    if (!byNumber.has(key)) throw new BuildError(`sections: no file starts with ${key}-`);
    files.push(byNumber.get(key));
  }
  return files;
}

/** Moves every ATX heading outside code fences down by `by` levels (at most level 6). */
export function demoteHeadings(text, by) {
  let fenced = false;
  return text
    .split("\n")
    .map((line) => {
      if (/^\s*(```|~~~)/.test(line)) fenced = !fenced;
      const m = fenced ? null : /^(#{1,6})(\s.*)$/.exec(line);
      return m ? "#".repeat(Math.min(6, m[1].length + by)) + m[2] : line;
    })
    .join("\n");
}

/** Replaces each include line with the named file, which must sit inside docs/report but not in private/. */
export function resolveIncludes(text, fromDir) {
  return text.replace(/^<!--\s*include:\s*(\S+)\s*-->$/gm, (marker, target, offset) => {
    const path = resolve(fromDir, target);
    if (!inReport(path)) throw new BuildError(`include outside docs/report: ${target}`);
    if (!existsSync(path)) throw new BuildError(`include not found: ${target}`);
    const above = text.slice(0, offset).match(/^#{1,6}(?=\s)/gm) ?? [];
    const level = above.length ? above[above.length - 1].length : 0;
    return demoteHeadings(readFileSync(path, "utf8").replace(/\r\n/g, "\n"), level).trimEnd();
  });
}

/** Parses and checks team.json; errors name the field, never a value or the parser's message. */
export function parseTeam(raw) {
  let team;
  try {
    team = JSON.parse(raw);
  } catch {
    throw new BuildError(`${TEAM_NAME} is not valid JSON`);
  }
  if (!team || typeof team !== "object" || Array.isArray(team)) throw new BuildError(`${TEAM_NAME}: must hold an object`);
  if (!Array.isArray(team.members) || team.members.length === 0) {
    throw new BuildError(`${TEAM_NAME}: members must be a non-empty list`);
  }
  const problems = team.members.flatMap((member, i) => memberProblems(member, `members[${i}]`));
  const approved = team[APPROVED_ON];
  if (approved !== undefined && typeof approved !== "string") problems.push(`${APPROVED_ON} must be text (found ${kind(approved)})`);
  if (problems.length) throw new BuildError(`${TEAM_NAME}: ${problems.join("; ")}`);
  return team;
}

const isScalar = (v) => typeof v === "string" || (typeof v === "number" && Number.isFinite(v));
/** The JSON kind of a value, for error lines that must not show the value itself. */
export const kind = (v) => {
  if (Array.isArray(v)) return `a list of ${[...new Set(v.map(kind))].join(", ") || "nothing"}`;
  return v === null ? "null" : typeof v === "string" ? "text" : typeof v;
};

/** Every shape problem of one member, each naming the field and the kind found, never a value. */
function memberProblems(member, where) {
  if (!member || typeof member !== "object" || Array.isArray(member)) return [`${where} must be an object`];
  const problems = [];
  for (const [, field] of MATRIX_COLUMNS) {
    const v = member[field];
    if (!(field in member)) problems.push(`${where}.${field} is missing`);
    else if (!(v === null || isScalar(v) || (Array.isArray(v) && v.every(isScalar)))) {
      problems.push(`${where}.${field} must be text, a number or a list of them (found ${kind(v)})`);
    }
  }
  if (typeof member.name !== "string" || member.name === "") problems.push(`${where}.name must be non-empty text`);
  const reviewed = member.reviewed_ai_output_for;
  if (reviewed !== undefined && !(Array.isArray(reviewed) && reviewed.every((v) => typeof v === "string"))) {
    problems.push(`${where}.reviewed_ai_output_for must be a list of text (found ${kind(reviewed)})`);
  }
  return problems;
}

/** One table cell: lists joined with "; ", empty as "None", Markdown and HTML characters neutralised. */
export function cell(value) {
  const text = Array.isArray(value) ? value.map(String).join("; ") : value === null ? "" : String(value);
  if (text === "") return "None";
  return text.replace(/\r\n|\r|\n/g, " ").replace(/[\\`*_[\]{}()#+!<>|~&]/g, (c) => `&#${c.charCodeAt(0)};`);
}

export function matrixTable(members) {
  const head = `| ${MATRIX_COLUMNS.map(([title]) => title).join(" | ")} |`;
  const rule = `|${MATRIX_COLUMNS.map(() => "---").join("|")}|`;
  const rows = members.map((m) => `| ${MATRIX_COLUMNS.map(([, field]) => cell(m[field])).join(" | ")} |`);
  return [head, rule, ...rows].join("\n");
}

/** Whether a reviewed_ai_output_for value covers a key: "5.12 testing" covers 5.12, "5.1" never does. */
export function covers(value, key) {
  if (/^\d+\.\d+$/.test(key)) return value === key || value.startsWith(`${key} `);
  return value.toLowerCase() === key.toLowerCase();
}

export function reviewers(members, key) {
  const names = members.filter((m) => (m.reviewed_ai_output_for ?? []).some((v) => covers(v, key))).map((m) => m.name);
  if (names.length === 0) throw new BuildError(`no member's reviewed_ai_output_for covers "${key}"`);
  return names.map(cell).join(", ");
}

/**
 * Fills the {{...}} markers of one section. `loadTeam` is called only when a marker needs it.
 * Returns the text and the warnings; a marker that cannot be filled throws, except an unset
 * {{matrix_approved_on}}, which stays visible and warns (throws with `final`).
 */
export function fillPlaceholders(text, file, loadTeam, { final = false } = {}) {
  const warnings = [];
  const filled = text.replace(/\{\{([^{}]*)\}\}/g, (marker, name) => {
    if (name === "role_contribution_matrix") return matrixTable(loadTeam().members);
    if (name.startsWith("reviewed_by:")) return reviewers(loadTeam().members, name.slice("reviewed_by:".length));
    if (name !== APPROVED_ON) throw new BuildError(`unknown placeholder ${marker} in ${file}`);
    const date = loadTeam()[APPROVED_ON];
    if (date) return cell(date);
    const why = `${marker} is not filled in ${file}: team.json has no ${APPROVED_ON}`;
    if (final) throw new BuildError(why);
    warnings.push(`warning: ${why}`);
    return marker;
  });
  if (filled.split(`{{${APPROVED_ON}}}`).join("").includes("{{")) throw new BuildError(`placeholder left in ${file}`);
  return { text: filled, warnings };
}

export function slug(text, used) {
  const base = text.toLowerCase().replace(/<[^>]*>/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "section";
  let id = base;
  for (let n = 2; used.has(id); n += 1) id = `${base}-${n}`;
  used.add(id);
  return id;
}

const escapeHtml = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/** The bytes of an image as a data URI; a diagram's SVG is preferred to its PNG. */
export function imageData(src, fromDir) {
  if (/^[a-z][a-z0-9+.-]*:/i.test(src)) throw new BuildError(`image is not a local file: ${src}`);
  let path = resolve(fromDir, decodeURIComponent(src));
  if (!inReport(path)) throw new BuildError(`image outside docs/report: ${src}`);
  const svg = path.replace(/\.png$/i, ".svg");
  if (path !== svg && dirname(path) === join(REPORT, "diagrams", "out") && existsSync(svg)) path = svg;
  if (!existsSync(path)) throw new BuildError(`image not found: ${src}`);
  const mime = MIME[extname(path).toLowerCase()];
  if (!mime) throw new BuildError(`image type not supported: ${src}`);
  const stem = basename(path, extname(path));
  const layout = LANDSCAPE.has(stem) ? "landscape" : FULL_PAGE.has(stem) ? "full-page" : NARROW.has(stem) ? "narrow" : "inline";
  return { uri: `data:${mime};base64,${readFileSync(path).toString("base64")}`, layout };
}

function configure(md) {
  md.renderer.rules.heading_open = (tokens, idx, options, env, self) => {
    const token = tokens[idx];
    const html = md.renderInline(tokens[idx + 1].content);
    const id = slug(html, env.used);
    token.attrSet("id", id);
    env.headings.push({ level: Number(token.tag.slice(1)), html, id });
    return self.renderToken(tokens, idx, options);
  };
  md.renderer.rules.image = (tokens, idx, options, env, self) => {
    const token = tokens[idx];
    const { uri, layout } = imageData(token.attrGet("src"), env.fromDir);
    const alt = escapeHtml(self.renderInlineAsText(token.children ?? [], options, env));
    return `<img class="${layout}" src="${uri}" alt="${alt}">`;
  };
  return md;
}

const pathBreaks = (text) =>
  text.replace(PATH_BREAK, (c, i, s) => (c === "/" && /\d/.test(s[i - 1]) && /\d/.test(s[i + 1]) ? c : `${c}<wbr>`));
// A dash before a digit (a date, a range such as [10]–[14], an ID such as UC-01) never ends a line.
const keepNumbers = (text) =>
  text.replace(/[^\s<>]+/g, (w) => (/[-–][[(]?\d/.test(w) ? `<span class="nw">${w}</span>` : w));

/** The text (never the tags) of one table cell: paths may wrap at separators, numbers never wrap. */
const cellText = (inner) => inner.replace(/(<[^>]*>)|[^<]+/g, (text, tag) => tag ?? keepNumbers(pathBreaks(text)));

/** Table cells: paths and URLs may wrap at their separators; a table of many columns gets a landscape page. */
export function tableLayout(html) {
  return html.replace(/<table>[\s\S]*?<\/table>/g, (table) => {
    const cells = table.replace(/(<t[dh](?:\s[^>]*)?>)([\s\S]*?)(<\/t[dh]>)/g, (_, open, inner, close) => open + cellText(inner) + close);
    const columns = (cells.match(/<tr>([\s\S]*?)<\/tr>/)?.[1].match(/<th[\s>]/g) ?? []).length;
    return columns >= WIDE_TABLE_COLUMNS ? `<div class="wide-table">${cells}</div>` : cells;
  });
}

/** Renders one section's Markdown; a paragraph holding only an image becomes a figure. */
export function renderSection(md, text, env) {
  const html = md
    .render(text, env)
    .replace(/<p><img class="([a-z-]+)" ([^>]*)><\/p>/g, '<figure class="$1"><img $2></figure>');
  const link = /href="([^"]*)"/g;
  for (let m = link.exec(html); m; m = link.exec(html)) {
    if (!/^(https?:|mailto:|#)/.test(m[1])) throw new BuildError(`link to a local file in ${env.file}: ${m[1]}`);
  }
  // A Markdown image is embedded as data; an <img> written as HTML is not, so its src is refused.
  const src = /<[a-z][^>]*?\ssrc\s*=\s*["']?([^"'\s>]*)/gi;
  for (let m = src.exec(html); m; m = src.exec(html)) {
    if (!m[1].startsWith("data:")) throw new BuildError(`image is not a local Markdown image in ${env.file}: ${m[1]}`);
  }
  return tableLayout(html);
}

const versionKey = (name) => (name.match(/\d+/g) ?? []).map(Number);
const newestFirst = (a, b) => {
  const [x, y] = [versionKey(a), versionKey(b)];
  for (let i = 0; i < Math.max(x.length, y.length); i += 1) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (y[i] ?? 0) - (x[i] ?? 0);
  return 0;
};
const listDirs = (dir) => (existsSync(dir) ? readdirSync(dir, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name) : []);
const localAppData = (env, home) => env.LOCALAPPDATA ?? join(home, "AppData", "Local");

/** markdown-it from an npx cache folder, newest version first. */
export function loadMarkdownIt(env = process.env, home = os.homedir()) {
  const local = localAppData(env, home);
  const caches = [env.npm_config_cache, join(local, "npm-cache"), env.APPDATA && join(env.APPDATA, "npm-cache"), join(home, ".npm")];
  const found = [];
  for (const cache of caches.filter(Boolean)) {
    for (const run of listDirs(join(cache, "_npx"))) {
      const pkg = join(cache, "_npx", run, "node_modules", "markdown-it", "package.json");
      if (existsSync(pkg)) found.push({ pkg, version: JSON.parse(readFileSync(pkg, "utf8")).version ?? "0" });
    }
  }
  if (found.length === 0) throw new BuildError("markdown-it not found in the npx cache; run any npx tool that brings it (for example hyperframes) once");
  found.sort((a, b) => newestFirst(a.version, b.version));
  const markdownIt = createRequire(found[0].pkg)("markdown-it");
  return configure(markdownIt({ html: true, linkify: false, typographer: false }));
}

/** A Chromium from CHROME_PATH or the Playwright and Puppeteer caches, newest first. */
export function findChrome(env = process.env, home = os.homedir()) {
  if (env.CHROME_PATH) {
    if (existsSync(env.CHROME_PATH)) return env.CHROME_PATH;
    throw new BuildError("CHROME_PATH does not name an existing file");
  }
  const local = localAppData(env, home);
  const bins = ["chrome-win64/chrome.exe", "chrome-win/chrome.exe", "chrome-linux64/chrome", "chrome-linux/chrome"];
  const roots = [
    [join(local, "ms-playwright"), /^chromium-\d+$/],
    [join(home, ".cache", "ms-playwright"), /^chromium-\d+$/],
    [join(home, ".cache", "puppeteer", "chrome"), /./],
  ];
  for (const [root, pattern] of roots) {
    for (const dir of listDirs(root).filter((d) => pattern.test(d)).sort(newestFirst)) {
      const bin = bins.map((b) => join(root, dir, b)).find(existsSync);
      if (bin) return bin;
    }
  }
  throw new BuildError("no Chromium found in the Playwright or Puppeteer cache; set CHROME_PATH to a Chrome or Chromium executable");
}

const CSS = `
@page { size: A4; margin: 18mm 17mm 18mm 17mm; @bottom-center { content: counter(page); font-size: 8pt; color: #555; } }
@page landscape { size: A4 landscape; margin: 14mm; @bottom-center { content: counter(page); font-size: 8pt; color: #555; } }
@page figure { size: A4; margin: 14mm 10mm 18mm 10mm; @bottom-center { content: counter(page); font-size: 8pt; color: #555; } }
@page :first { @bottom-center { content: none; } }
body { font-family: "Segoe UI", Arial, Helvetica, sans-serif; font-size: 10pt; line-height: 1.38; color: #111; }
h1 { break-before: page; font-size: 17pt; margin: 0 0 8pt; }
h2 { font-size: 13pt; margin: 14pt 0 6pt; } h3 { font-size: 11.5pt; margin: 12pt 0 4pt; } h4, h5, h6 { font-size: 10.5pt; margin: 10pt 0 4pt; }
h1, h2, h3, h4, h5, h6 { break-after: avoid; }
p, li { orphans: 3; widows: 3; } p { margin: 0 0 6pt; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 8pt; font-size: 8pt; line-height: 1.25; }
th, td { border: 0.5pt solid #888; padding: 2pt 3pt; vertical-align: top; text-align: left; overflow-wrap: break-word; word-break: normal; hyphens: manual; }
th code, td code { overflow-wrap: break-word; }
.nw { white-space: nowrap; } .wide-table { page: landscape; } .wide-table table { font-size: 7.5pt; margin: 0; }
th { background: #eee; } thead { display: table-header-group; } tr { break-inside: avoid; }
code { font-family: Consolas, "Courier New", monospace; font-size: 0.92em; overflow-wrap: anywhere; }
pre { white-space: pre-wrap; font-size: 8pt; background: #f4f4f4; padding: 5pt; break-inside: avoid; }
figure { margin: 8pt 0; text-align: center; break-inside: avoid; }
figure img { max-width: 100%; max-height: 236mm; } figure.narrow img { max-width: 66%; }
figure.landscape, figure.full-page { margin: 0; } :is(figure.landscape, figure.full-page) img { width: 100%; height: auto; object-fit: contain; }
figure.landscape { page: landscape; } figure.landscape img { max-height: 172mm; }
figure.full-page { page: figure; break-before: page; break-after: page; } figure.full-page img { max-height: 248mm; }
:is(h2, h3, h4):has(+ figure.full-page) { page: figure; break-before: page; } :is(h2, h3, h4) + figure.full-page { break-before: avoid; }
.title-page { text-align: center; padding-top: 60mm; } .title-page .title { font-size: 24pt; font-weight: 700; margin-bottom: 14pt; }
.title-page p { font-size: 12pt; margin: 6pt 0; }
.toc { break-before: page; } .toc .toc-title { font-size: 17pt; font-weight: 700; margin-bottom: 8pt; }
.toc ol { list-style: none; padding-left: 0; margin: 0; } .toc ol ol { padding-left: 14pt; font-size: 9pt; }
.toc li { margin: 2pt 0; } .toc a { color: #111; text-decoration: none; }
`;

function tocHtml(headings) {
  const items = [];
  for (const h of headings.filter((x) => x.level <= 2)) {
    const link = `<a href="#${h.id}">${h.html}</a>`;
    if (h.level === 1) items.push({ link, children: [] });
    else if (items.length) items[items.length - 1].children.push(`<li>${link}</li>`);
  }
  const list = items.map((i) => `<li>${i.link}${i.children.length ? `<ol>${i.children.join("")}</ol>` : ""}</li>`);
  return `<nav class="toc"><p class="toc-title">Contents</p><ol>${list.join("\n")}</ol></nav>`;
}

const TITLE_PAGE = `<section class="title-page">
<p class="title">${escapeHtml(TITLE)}</p>
<p>SWE307 Software Systems Analysis and Design</p>
<p>Term Project Report, Fall 2026</p>
<p>Source code: <a href="${REPO_URL}">${REPO_URL}</a></p>
<p>Group members and their contributions: Section 5.13</p>
</section>`;

/** How often "TBD" (any case) stands in the page's text: tags, their attributes and code blocks do not count. */
export function countTbd(html) {
  const text = html.replace(/<pre\b[^>]*>[\s\S]*?<\/pre>/gi, " ").replace(/<[^>]*>/g, " ");
  return (text.match(/TBD/gi) ?? []).length;
}

/** Stops the build when "TBD" is left in the report; the message gives the count, never the text around it. */
export function checkNoTbd(html) {
  const count = countTbd(html);
  if (count > 0) throw new BuildError(`${count} "TBD" left in the report outside code blocks`);
}

/** The text of team.json; a missing file or a folder in its place stops the build with one line. */
function readTeamText(readTeam) {
  try {
    return readTeam();
  } catch (err) {
    if (err?.code === "ENOENT") throw new BuildError(`${TEAM_NAME} not found: the 5.13 matrix and the 5.14 Reviewed-by cells are filled from it`);
    if (err?.code === "EISDIR") throw new BuildError(`${TEAM_NAME} is a folder, not a file`);
    throw err;
  }
}

/** Reads, fills and renders every section; returns the whole HTML page and the warnings. */
export function buildHtml(md, { final = false, readTeam = () => readFileSync(TEAM_FILE, "utf8"), sections = SECTIONS } = {}) {
  let team;
  const loadTeam = () => (team ??= parseTeam(readTeamText(readTeam)));
  const env = { used: new Set(), headings: [], fromDir: sections, file: "" };
  const warnings = [];
  const parts = sectionFiles(readdirSync(sections)).map((file) => {
    const source = readFileSync(join(sections, file), "utf8").replace(/\r\n/g, "\n");
    const filled = fillPlaceholders(resolveIncludes(source, sections), file, loadTeam, { final });
    warnings.push(...filled.warnings);
    env.file = file;
    return `<section class="report-section">\n${renderSection(md, filled.text, env)}</section>`;
  });
  const html = `<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>${escapeHtml(TITLE)}</title>\n<style>${CSS}</style>\n</head>\n<body>\n${TITLE_PAGE}\n${tocHtml(env.headings)}\n${parts.join("\n")}\n</body>\n</html>\n`;
  checkNoTbd(html);
  const local = [REPO, os.homedir()].some((p) => html.includes(p) || html.includes(p.split(sep).join("/")));
  if (local || /file:\//i.test(html)) throw new BuildError("the HTML would hold a local path");
  return { html, warnings, headings: env.headings };
}

function printPdf(chrome, htmlPath, pdfPath) {
  const profile = mkdtempSync(join(os.tmpdir(), "report-chrome-"));
  try {
    const run = spawnSync(chrome, [
      "--headless", "--disable-gpu", "--no-first-run", "--no-default-browser-check", `--user-data-dir=${profile}`,
      "--no-pdf-header-footer", "--print-to-pdf-no-header", "--generate-pdf-document-outline",
      `--print-to-pdf=${pdfPath}`, pathToFileURL(htmlPath).href,
    ], { timeout: CHROME_TIMEOUT_MS, stdio: "ignore", windowsHide: true });
    if (run.error) {
      const code = run.error.code ?? "error";
      throw new BuildError(code === "ETIMEDOUT" ? "Chromium did not finish printing the PDF" : `could not start Chromium (${code})`);
    }
    if (run.status !== 0 || !existsSync(pdfPath)) throw new BuildError(`Chromium could not print the PDF (exit ${run.status})`);
  } finally {
    rmSync(profile, { recursive: true, force: true });
  }
}

/**
 * The one stderr line for an expected failure: a BuildError, or an OS error named by its call, file and
 * code (never its message, which holds absolute paths). Null for anything else, which is rethrown.
 */
export function failureLine(err) {
  if (err instanceof BuildError) return `build: ${err.message}`;
  if (typeof err?.code !== "string" || !err.syscall) return null;
  const file = !err.path ? "a file" : within(REPO, err.path) ? rel(err.path) : basename(err.path);
  const hint = ["EBUSY", "EPERM"].includes(err.code) ? "; close it in any viewer and run again" : "";
  return `build: cannot ${err.syscall} ${file} (${err.code})${hint}`;
}

export function main(argv) {
  const unknown = argv.filter((a) => a !== "--final");
  if (unknown.length) throw new BuildError(`unknown option ${unknown[0]}; the only option is --final`);
  const md = loadMarkdownIt();
  const chrome = findChrome();
  const { html, warnings } = buildHtml(md, { final: argv.includes("--final") });
  mkdirSync(BUILD, { recursive: true });
  const htmlPath = join(BUILD, "report.html");
  const pdfPath = join(BUILD, "report.pdf");
  writeFileSync(htmlPath, html, "utf8");
  rmSync(pdfPath, { force: true });
  printPdf(chrome, htmlPath, pdfPath);
  for (const w of warnings) process.stdout.write(`build: ${w}\n`);
  process.stdout.write(`build: wrote ${rel(htmlPath)} and ${rel(pdfPath)}\n`);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    main(process.argv.slice(2));
  } catch (err) {
    const line = failureLine(err);
    if (line === null) throw err;
    process.stderr.write(`${line}\n`);
    process.exitCode = 1;
  }
}
