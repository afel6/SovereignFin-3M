// Builds src/data/recorded.json: answers saved from the live system plus the README's known limitations.
import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const SHORT_COMMIT = 7;
const DATE_CHARS = 10;
const BYTES_PER_KB = 1024;
const OUT_PATH = 'frontend/web/src/data/recorded.json';
const SAMPLES_DIR = 'frontend/explorer/samples';
const RUNS_PATH = 'evaluation/core/runs.csv';
const REPLIES_PATH = 'evaluation/core/replies.jsonl';
const QUESTION_PATHS = ['questions.csv', 'questions_two_source.csv', 'questions_heldout.csv']
  .map((file) => `evaluation/core/${file}`);
const QUESTION_FILES_NAMED = 'evaluation/core/questions.csv, questions_two_source.csv or questions_heldout.csv';
const BENCHMARK_ARM = 'system';
const OUTCOMES_PATH = 'evaluation/kg/outcomes.jsonl';
const TEMPLATES_PATH = 'evaluation/kg/questions.py';
const RESULTS_PATH = 'evaluation/kg/results.md';
const TICKERS_PATH = 'data_pipeline/reference/tickers.csv';
const README_PATH = 'README.md';

/** A problem with an input or the output file; its message is the one line main prints. */
class RecordedError extends Error {}

const cannotRead = (path, code) => new RecordedError(`recorded: cannot read ${path} (${code ?? 'unknown'})`);
const missing = (path, what) => new RecordedError(`recorded: ${path} has no ${what}`);
const badShape = (path) => new RecordedError(`recorded: ${path} has an unexpected shape`);
const isObject = (value) => typeof value === 'object' && value !== null && !Array.isArray(value);

function readText(root, rel) {
  try {
    return readFileSync(join(root, rel), 'utf8');
  } catch (err) {
    throw cannotRead(rel, err.code);
  }
}

function parseJson(text, rel) {
  try {
    return JSON.parse(text);
  } catch {
    throw new RecordedError(`recorded: ${rel} is not valid JSON`);
  }
}

/** RFC 4180 parser: quoted fields, "" escapes, commas and newlines inside quotes. Returns objects by header. */
export function parseCsv(text) {
  const rows = [];
  let row = [];
  let field = '';
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quoted) {
      if (ch !== '"') field += ch;
      else if (text[i + 1] === '"') {
        field += '"';
        i += 1;
      } else quoted = false;
    } else if (ch === '"') quoted = true;
    else if (ch === ',') {
      row.push(field);
      field = '';
    } else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && text[i + 1] === '\n') i += 1;
      row.push(field);
      rows.push(row);
      row = [];
      field = '';
    } else field += ch;
  }
  if (field !== '' || row.length > 0) {
    row.push(field);
    rows.push(row);
  }
  const [header = [], ...body] = rows.filter((r) => !(r.length === 1 && r[0] === ''));
  return body.map((r) => Object.fromEntries(header.map((name, i) => [name, r[i] ?? ''])));
}

function readCsv(root, rel) {
  return parseCsv(readText(root, rel));
}

/** One JSON object per non-blank line. */
function readJsonl(root, rel) {
  return readText(root, rel)
    .split('\n')
    .filter((line) => line.trim() !== '')
    .map((line) => {
      const row = parseJson(line, rel);
      if (!isObject(row)) throw badShape(rel);
      return row;
    });
}

const SAMPLE_FIELDS = ['q', 'body', 'commit', 'recorded_at'];
const list = (value) => (value === '' ? [] : value.split(';'));
const shortCommit = (sha) => sha.slice(0, SHORT_COMMIT);

/** The parts of a full /ask reply a card shows; the trace only when the reply holds one. */
function replyParts(body) {
  const citations = body.citations ?? [];
  const trace = Array.isArray(body.trace) ? { trace: body.trace } : {};
  return {
    answer: body.answer,
    outcome: body.outcome,
    route: body.route,
    warnings: body.warnings,
    latency_ms: body.latency_ms,
    citations,
    cited_ids: citations.map((c) => c.id),
    chart: body.chart ?? null,
    ...trace,
    not_recorded: trace.trace ? [] : ['trace'],
  };
}

function sampleAnswers(root) {
  let files;
  try {
    files = readdirSync(join(root, SAMPLES_DIR)).filter((f) => f.endsWith('.json')).sort();
  } catch (err) {
    throw cannotRead(SAMPLES_DIR, err.code);
  }
  return files.map((file) => {
    const rel = `${SAMPLES_DIR}/${file}`;
    const sample = parseJson(readText(root, rel), rel);
    for (const field of SAMPLE_FIELDS) {
      if (typeof sample?.[field] !== 'string') throw new RecordedError(`recorded: ${rel} has no ${field}`);
    }
    const body = parseJson(sample.body, rel);
    if (!isObject(body)) throw badShape(rel);
    const stem = file.slice(0, -'.json'.length);
    return {
      id: `sample:${stem}`,
      group: 'sample',
      kind: stem.split('-')[0],
      question: sample.q,
      ticker: body.citations?.[0]?.ticker ?? null,
      commit: shortCommit(sample.commit),
      recorded_at: sample.recorded_at.slice(0, DATE_CHARS),
      source: rel,
      ...replyParts(body),
    };
  });
}

/** The saved reply of each system-arm pair, by question id, with the run row it was written beside. */
function systemReplies(root) {
  const lines = readJsonl(root, REPLIES_PATH).filter((l) => l.arm === BENCHMARK_ARM);
  return new Map(lines.map((l) => [l.id, l]));
}

/** The reply of this very ask (same start time and code), or null: an older ask's or an errored ask's is not it. */
function replyOf(replies, run) {
  const line = replies.get(run.id);
  const same = line?.started_at === run.started_at && line?.code_version === run.code_version;
  return same && isObject(line.reply) ? line.reply : null;
}

/** What runs.csv alone holds of an ask: no citation texts, chart or trace. */
const csvParts = (run) => ({
  answer: run.answer,
  outcome: run.outcome,
  route: list(run.route),
  warnings: list(run.warnings),
  latency_ms: Number(run.latency_ms),
  citations: [],
  cited_ids: list(run.cited_ids),
  chart: null,
  not_recorded: ['citations', 'chart', 'trace'],
});

/** The last runs.csv row of each question asked in the system arm, in first-ask order. */
function lastSystemRows(root) {
  const rows = readCsv(root, RUNS_PATH).filter((r) => r.arm === BENCHMARK_ARM);
  return [...new Map(rows.map((r) => [r.id, r])).values()];
}

function benchmarkAnswers(root) {
  const questions = new Map(QUESTION_PATHS.flatMap((rel) => readCsv(root, rel)).map((q) => [q.id, q]));
  const replies = systemReplies(root);
  return lastSystemRows(root).map((run) => {
    const q = questions.get(run.id);
    if (!q) {
      throw new RecordedError(`recorded: ${RUNS_PATH}: ${run.id} has no question in ${QUESTION_FILES_NAMED}`);
    }
    const reply = replyOf(replies, run);
    return {
      id: `core:${run.id}`,
      group: 'benchmark',
      kind: run.kind,
      question: q.question,
      ticker: q.ticker === '' ? null : q.ticker,
      commit: shortCommit(run.code_version),
      recorded_at: run.started_at.slice(0, DATE_CHARS),
      source: reply ? REPLIES_PATH : RUNS_PATH,
      ...(reply ? replyParts(reply) : csvParts(run)),
    };
  });
}

/** Question templates per relation from the TEMPLATES block of questions.py. */
function parseTemplates(root) {
  const text = readText(root, TEMPLATES_PATH);
  const block = /TEMPLATES\s*:[^=]*=\s*\{([\s\S]*?)\n\}/.exec(text);
  if (!block) throw missing(TEMPLATES_PATH, 'TEMPLATES block');
  const strings = /"((?:[^"\\]|\\.)*)"/g;
  const out = {};
  const entry = /"(\w+)"\s*:\s*\(\s*((?:"(?:[^"\\]|\\.)*"\s*,?\s*)+)\)/g;
  for (const m of block[1].matchAll(entry)) {
    out[m[1]] = [...m[2].matchAll(strings)].map((s) => parseJson(`"${s[1]}"`, TEMPLATES_PATH));
  }
  return out;
}

/** The commit of the live level: "- Code: <sha>" or "- Code: retrieval level <sha>; live level <sha>". */
function kgCommit(root) {
  const m = /^- Code: (?:.*?\blive level )?([0-9a-f]{7,40})\b/m.exec(readText(root, RESULTS_PATH));
  if (!m) throw missing(RESULTS_PATH, '"- Code:" line');
  return shortCommit(m[1]);
}

function kgCitations(row, ticker) {
  const ids = row.citations ?? [];
  const texts = row.citation_texts;
  if (!Array.isArray(ids) || !Array.isArray(texts) || ids.length !== texts.length) return null;
  return ids.map((id, i) => ({ id, source: id.startsWith('kg:') ? 'kg' : 'rag', ticker, text: texts[i] }));
}

function kgAnswers(root) {
  const templates = parseTemplates(root);
  const names = new Map(readCsv(root, TICKERS_PATH).map((t) => [t.ticker, t.company_name]));
  const commit = kgCommit(root);
  const rows = readJsonl(root, OUTCOMES_PATH).filter((r) => r.level === 'live' && r.arm === 'kg_on');
  return rows.map((row) => {
    const [relation, ticker, index] = String(row.question_id).split(':');
    const template = templates[relation]?.[Number(index)];
    const name = names.get(ticker);
    if (template === undefined) {
      throw new RecordedError(`recorded: ${OUTCOMES_PATH}: ${row.question_id} has no template in ${TEMPLATES_PATH}`);
    }
    if (name === undefined) {
      throw new RecordedError(`recorded: ${OUTCOMES_PATH}: ${ticker} is not in ${TICKERS_PATH}`);
    }
    const citations = kgCitations(row, ticker);
    return {
      id: `kg:${row.question_id}`,
      group: 'kg',
      kind: relation,
      question: template.replaceAll('{name}', name),
      ticker,
      commit,
      recorded_at: null,
      source: OUTCOMES_PATH,
      answer: row.answer,
      outcome: row.outcome,
      route: row.route,
      warnings: [],
      latency_ms: null,
      citations: citations ?? [],
      cited_ids: row.citations ?? [],
      chart: null,
      not_recorded: citations ? ['latency', 'chart', 'trace'] : ['latency', 'citations', 'chart', 'trace'],
    };
  });
}

const stripMarks = (s) => s.replaceAll('**', '').replaceAll('`', '');

function limitFrom(bullet) {
  const m = /^\*\*(.+?)\*\*\s*([\s\S]*)$/.exec(bullet);
  return m ? { title: stripMarks(m[1]), text: stripMarks(m[2]) } : { title: '', text: stripMarks(bullet) };
}

function limits(root) {
  const lines = readText(root, README_PATH).split(/\r?\n/);
  const start = lines.findIndex((l) => l.trim() === '### Known limitations');
  if (start < 0) throw missing(README_PATH, '"### Known limitations" section');
  const bullets = [];
  for (const line of lines.slice(start + 1)) {
    if (/^#/.test(line)) break;
    if (line.startsWith('- ')) bullets.push(line.slice(2).trim());
    else if (line.trim() !== '' && bullets.length > 0) bullets[bullets.length - 1] += ` ${line.trim()}`;
  }
  return bullets.map(limitFrom);
}

export function buildRecorded(root) {
  return {
    answers: [...sampleAnswers(root), ...benchmarkAnswers(root), ...kgAnswers(root)],
    limits: limits(root),
  };
}

const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

export function main(root = REPO_ROOT) {
  try {
    const data = buildRecorded(root);
    const text = `${JSON.stringify(data)}\n`;
    try {
      writeFileSync(join(root, OUT_PATH), text, 'utf8');
    } catch (err) {
      throw new RecordedError(`recorded: cannot write src/data/recorded.json (${err.code ?? 'unknown'})`);
    }
    const kb = Math.round(Buffer.byteLength(text, 'utf8') / BYTES_PER_KB);
    process.stdout.write(`recorded: wrote src/data/recorded.json, ${data.answers.length} answers, ${kb} KB\n`);
    return 0;
  } catch (err) {
    const message = err instanceof RecordedError ? err.message : `recorded: failed (${err?.name ?? 'Error'})`;
    process.stderr.write(`${message}\n`);
    return 1;
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exitCode = main();
}
