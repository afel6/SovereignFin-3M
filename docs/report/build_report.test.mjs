// Checks for the report build's placeholders, includes, sections, figure layouts and failure lines.
// Run: node --test docs/report/build_report.test.mjs

import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
  BuildError,
  buildHtml,
  cell,
  checkNoTbd,
  countTbd,
  covers,
  demoteHeadings,
  failureLine,
  fillPlaceholders,
  imageData,
  matrixTable,
  parseTeam,
  renderSection,
  resolveIncludes,
  reviewers,
  sectionFiles,
  tableLayout,
} from "./build_report.mjs";

const SECRET = "PrivateValue-9f3c 99990000";
const member = (over = {}) => ({
  name: "Member A",
  student_id: "1001",
  course_section: "Section 1",
  roles: ["Project Manager", "System Architect"],
  report_sections: ["5.1", "5.5"],
  diagrams: [],
  code: "orchestrator/",
  other: "",
  reviewed_ai_output_for: ["5.1", "source code"],
  ...over,
});
const team = (over = {}) => ({ members: [member(), member({ name: "Member B", reviewed_ai_output_for: ["5.12 testing", "Tests"] })], ...over });
const noTeam = () => assert.fail("team.json must not be read for a section without markers");

test("sectionFiles returns 01 to 15 in order and names a missing or doubled number", () => {
  const names = Array.from({ length: 15 }, (_, i) => `${String(15 - i).padStart(2, "0")}-s.md`);
  assert.deepEqual(sectionFiles([...names, "README.md"]), [...names].reverse());
  assert.throws(() => sectionFiles(names.slice(1)), { message: "sections: no file starts with 15-" });
  assert.throws(() => sectionFiles([...names, "05-other.md"]), { message: "sections: more than one file starts with 05-" });
});

test("demoteHeadings moves headings outside code fences only", () => {
  const text = "# A\n## B\n```\n# not a heading\n```\n###### F";
  assert.equal(demoteHeadings(text, 2), "### A\n#### B\n```\n# not a heading\n```\n###### F");
});

test("the matrix has the 8 brief columns, joins lists with '; ' and writes None for an empty value", () => {
  const lines = matrixTable([member()]).split("\n");
  assert.equal(
    lines[0],
    "| Student name | Student ID | Course Section | Role(s) | Report sections written | Diagrams produced | Code / modules developed | Other contributions |",
  );
  assert.equal(lines[1], "|---|---|---|---|---|---|---|---|");
  assert.equal(lines[2], "| Member A | 1001 | Section 1 | Project Manager; System Architect | 5.1; 5.5 | None | orchestrator/ | None |");
});

test("a cell cannot break the table, add markup or open a placeholder", () => {
  assert.equal(cell("a|b\nc{{x}}<i>"), "a&#124;b c&#123;&#123;x&#125;&#125;&#60;i&#62;");
  assert.equal(cell(null), "None");
  assert.equal(cell(99990000), "99990000");
});

test("a section key matches itself or itself plus a space, never a longer number", () => {
  assert.ok(covers("5.12 testing", "5.12"));
  assert.ok(covers("5.1", "5.1"));
  assert.ok(!covers("5.12", "5.1"));
  assert.ok(!covers("5.1x", "5.1"));
  assert.ok(covers("Tests", "tests"));
  assert.ok(!covers("tests ", "tests"));
});

test("reviewers joins every matching name in member order and fails when none matches", () => {
  const members = team({ members: [member({ name: "B", reviewed_ai_output_for: ["5.12 implementation"] }), member({ name: "A", reviewed_ai_output_for: ["5.12 testing"] })] }).members;
  assert.equal(reviewers(members, "5.12"), "B, A");
  assert.throws(() => reviewers(members, "5.1"), BuildError);
});

test("fillPlaceholders fills the matrix and the reviewer cells", () => {
  const text = "{{role_contribution_matrix}}\n| 5.1 | {{reviewed_by:5.1}} |\n| t | {{reviewed_by:tests}} |";
  const { text: out, warnings } = fillPlaceholders(text, "x.md", () => team());
  assert.ok(out.startsWith("| Student name |"));
  assert.ok(out.includes("| 5.1 | Member A |"));
  assert.ok(out.includes("| t | Member B |"));
  assert.deepEqual(warnings, []);
});

test("an unset approval date stays visible with a warning, and fails with --final", () => {
  const text = "Approved on {{matrix_approved_on}}.";
  const draft = fillPlaceholders(text, "13.md", () => team());
  assert.equal(draft.text, text);
  assert.equal(draft.warnings.length, 1);
  assert.throws(() => fillPlaceholders(text, "13.md", () => team(), { final: true }), BuildError);
  assert.equal(fillPlaceholders(text, "13.md", () => team({ matrix_approved_on: "5 Dec 2026" })).text, "Approved on 5 Dec 2026.");
});

test("an unknown or broken placeholder stops the build; a section without markers never reads team.json", () => {
  assert.throws(() => fillPlaceholders("{{owner}}", "x.md", () => team()), { message: "unknown placeholder {{owner}} in x.md" });
  assert.throws(() => fillPlaceholders("{{reviewed_by:5.1}", "x.md", () => team()), { message: "placeholder left in x.md" });
  assert.equal(fillPlaceholders("plain text", "x.md", noTeam).text, "plain text");
});

test("team.json errors name the field and never a value", () => {
  const bad = [
    `{"members": [{"name": "${SECRET}"`,
    JSON.stringify({ members: [member({ name: SECRET, student_id: undefined })] }),
    JSON.stringify({ members: [member({ name: SECRET, roles: { nested: SECRET } })] }),
    JSON.stringify({ members: [member({ name: SECRET, reviewed_ai_output_for: SECRET })] }),
    JSON.stringify({ members: [member({ name: SECRET })], matrix_approved_on: 5 }),
  ];
  for (const raw of bad) {
    assert.throws(() => parseTeam(raw), (err) => err instanceof BuildError && !err.message.includes("PrivateValue") && !err.message.includes("9999"));
  }
  assert.throws(() => parseTeam(bad[1]), { message: "docs/report/private/team.json: members[0].student_id is missing" });
  assert.equal(parseTeam(JSON.stringify(team())).members.length, 2);
});

const headers = (columns) => Array.from({ length: columns }, (_, i) => `<th>H${i}</th>`).join("\n");
const table = (columns, body) =>
  `<table>\n<thead>\n<tr>\n${headers(columns)}\n</tr>\n</thead>\n<tbody>\n<tr>\n<td>${body}</td>\n</tr>\n</tbody>\n</table>`;

test("a path or URL in a table cell can wrap after a slash or an underscore", () => {
  const out = tableLayout(table(2, "see https://x.org/a_b/c.py and <code>docs/contracts.md#timeouts</code>"));
  const want = "see https://x.org/<wbr>a_<wbr>b/<wbr>c.py and <code>docs/<wbr>contracts.md#timeouts</code>";
  assert.ok(out.includes(`<td>${want}</td>`));
  assert.ok(out.includes("<th>H0</th>"));
});

test("numbers and ordinary words in a table cell get no break opportunity", () => {
  const body = "202,368 6.083 1/2 Student ID e.g. Oper. Res. 24 h / 365 days &amp; &#124; long-context";
  assert.ok(tableLayout(table(2, body)).includes(`<td>${body}</td>`));
});

test("a date, a range, an ID or a negative number in a table cell stays on one line", () => {
  const out = tableLayout(table(2, "on 2026-11-24, [10]–[14], UC-01 and -37,690 (2026-11-30)"));
  const nw = (w) => `<span class="nw">${w}</span>`;
  assert.ok(out.includes(`<td>on ${nw("2026-11-24,")} ${nw("[10]–[14],")} ${nw("UC-01")} and ${nw("-37,690")} ${nw("(2026-11-30)")}</td>`));
});

test("tags, attributes and text outside tables are left as they are", () => {
  const link = '<a href="https://x.org/a_b">x.org/a</a>';
  const out = tableLayout(`<p>a/b c_d</p>\n${table(2, link)}`);
  assert.ok(out.startsWith("<p>a/b c_d</p>"));
  assert.ok(out.includes('<td><a href="https://x.org/a_b">x.org/<wbr>a</a></td>'));
});

test("a table of 12 or more columns gets a landscape page, a narrower one stays in the text", () => {
  assert.match(tableLayout(table(12, "1")), /^<div class="wide-table"><table>[\s\S]*<\/table><\/div>$/);
  assert.match(tableLayout(table(11, "1")), /^<table>/);
});

const sectionsDir = () => fileURLToPath(new URL("./sections/", import.meta.url));

test("the ER diagram is embedded as its SVG at a narrower width", () => {
  const { uri, layout } = imageData("../diagrams/out/er.png", sectionsDir());
  assert.equal(layout, "narrow");
  assert.ok(uri.startsWith("data:image/svg+xml;base64,"));
});

test("every wide figure gets a landscape page, every tall one a portrait page of its own, others stay in the text", () => {
  const diagram = (stem) => `../diagrams/out/${stem}.png`;
  const landscape = [diagram("component"), diagram("deployment"), diagram("fishbone"), diagram("dfd-context"), "../calc/out/pert.png"];
  const fullPage = [diagram("sequence-ask"), diagram("sequence-redflags"), "../calc/out/wbs.png", diagram("architecture")];
  for (const src of landscape) assert.equal(imageData(src, sectionsDir()).layout, "landscape", src);
  for (const src of fullPage) assert.equal(imageData(src, sectionsDir()).layout, "full-page", src);
  assert.equal(imageData("../calc/out/gantt.png", sectionsDir()).layout, "inline");
});

test("an include is replaced by its file, its headings moved below the heading the marker sits under", () => {
  const target = "../calc/out/decision_tables.md";
  const title = readFileSync(join(sectionsDir(), target), "utf8").split("\n")[0];
  assert.match(title, /^# \S/);
  const out = resolveIncludes(`## X\n<!-- include: ${target} -->`, sectionsDir()).split("\n");
  assert.equal(out[0], "## X");
  assert.equal(out[1], title.replace(/^# /, "### "));
});

test("an include in private/ or outside docs/report is refused before the file is looked up", () => {
  const refused = (target) => ({ message: `include outside docs/report: ${target}` });
  const include = (target) => () => resolveIncludes(`<!-- include: ${target} -->`, sectionsDir());
  for (const target of ["../private/x.md", "../../README.md"]) assert.throws(include(target), refused(target));
  // On Windows ../PRIVATE is the same folder as ../private; on a case-sensitive file system it is another one.
  assert.throws(include("../PRIVATE/x.md"), process.platform === "win32" ? refused("../PRIVATE/x.md") : BuildError);
});

test("an image written as HTML is refused unless it is embedded data; escaped markup in code is text", () => {
  const md = { render: (text) => text };
  const env = { file: "x.md" };
  for (const img of ['<img src="https://x.org/a.png">', "<IMG alt='a' SRC='http://x.org/a.png'>", "<img src=a.png>"]) {
    assert.throws(() => renderSection(md, img, env), { message: /^image is not a local Markdown image in x\.md: / }, img);
  }
  assert.doesNotThrow(() => renderSection(md, '<img src="data:image/png;base64,AA" alt="x">', env));
  assert.doesNotThrow(() => renderSection(md, "<code>&lt;img src=&quot;https://x.org/a.png&quot;&gt;</code>", env));
});

test("TBD counts in text and table cells, in any case, but not in a code block, a tag or an attribute", () => {
  const html = '<p>Owner: TBD</p><table><tr><td>tbd</td></tr></table><pre><code>TBD = 1</code></pre>' +
    '<img src="data:image/png;base64,AATBDx+TBD/9" alt="x"><a title="TBD" href="#a">ok</a><p><code>TBD</code></p>';
  assert.equal(countTbd(html), 3);
  assert.equal(countTbd("<p>Done.</p><pre class=\"x\">TBD</pre>"), 0);
});

test("a TBD left in the report stops the build with the count only", () => {
  const html = `<td>${SECRET} TBD</td><td>TBD</td>`;
  assert.throws(() => checkNoTbd(html), (err) => {
    assert.ok(err instanceof BuildError);
    assert.equal(err.message, '2 "TBD" left in the report outside code blocks');
    return true;
  });
  assert.doesNotThrow(() => checkNoTbd("<p>All filled.</p>"));
});

/** A temporary sections folder of 15 files, the 03 file holding `body`; it is removed when the test ends. */
function sectionsWith(t, body) {
  const dir = mkdtempSync(join(tmpdir(), "report-sections-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  for (let n = 1; n <= 15; n += 1) {
    writeFileSync(join(dir, `${String(n).padStart(2, "0")}-s.md`), n === 3 ? body : `Section ${n}.\n`, "utf8");
  }
  return dir;
}
const build = (t, body, options = {}) => buildHtml({ render: (text) => `<p>${text}</p>` }, { sections: sectionsWith(t, body), ...options });

test("the build stops on a TBD left in a section, with the count only", (t) => {
  assert.throws(() => build(t, `Owner: ${SECRET} TBD`), { message: '1 "TBD" left in the report outside code blocks' });
});

test("the build stops on a link to a local file or a file URL, and accepts 'file:' in prose", (t) => {
  assert.throws(() => build(t, '<a href="notes.md">notes</a>'), { message: "link to a local file in 03-s.md: notes.md" });
  assert.throws(() => build(t, "Open FILE:///c/x"), { message: "the HTML would hold a local path" });
  assert.ok(build(t, "Dockerfile: base image; profile: dev; Output file: report.pdf").html.includes("Output file:"));
});

test("team.json is read through the readTeam option; a missing file or a folder stops the build with one line", (t) => {
  const matrix = "{{role_contribution_matrix}}";
  assert.ok(build(t, matrix, { readTeam: () => JSON.stringify(team()) }).html.includes("| Member A |"));
  const failing = (code) => () => {
    throw Object.assign(new Error(`${code}: ${SECRET}`), { code });
  };
  assert.throws(() => build(t, matrix, { readTeam: failing("ENOENT") }), { message: /^docs\/report\/private\/team\.json not found: / });
  assert.throws(() => build(t, matrix, { readTeam: failing("EISDIR") }), { message: "docs/report/private/team.json is a folder, not a file" });
  assert.throws(() => build(t, matrix, { readTeam: failing("EACCES") }), { code: "EACCES" });
});

test("an OS error becomes one line naming the call, the file and the code, never the error's message", () => {
  const pdf = fileURLToPath(new URL("./build/report.pdf", import.meta.url));
  const locked = Object.assign(new Error(`EPERM: operation not permitted, rm '${pdf}'`), { code: "EPERM", syscall: "rm", path: pdf });
  assert.equal(failureLine(locked), "build: cannot rm docs/report/build/report.pdf (EPERM); close it in any viewer and run again");
  assert.equal(failureLine({ code: "EISDIR", syscall: "read" }), "build: cannot read a file (EISDIR)");
  assert.equal(failureLine({ code: "ENOENT", syscall: "open", path: join(tmpdir(), "x", "y.md") }), "build: cannot open y.md (ENOENT)");
  assert.equal(failureLine(new BuildError("no Chromium found")), "build: no Chromium found");
  assert.equal(failureLine(new Error("unexpected")), null);
  assert.equal(failureLine({ code: "ERR_X" }), null);
});
