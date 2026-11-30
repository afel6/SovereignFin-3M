import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { asAskResponse } from '../src/lib/askShape.ts';
import { buildRecorded, main, parseCsv } from './recorded.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(here, '..', '..', '..');
const RECORDED_JSON = path.resolve(here, '..', 'src', 'data', 'recorded.json');
const SAMPLE_COUNT = 4;
// One per system-arm question of the core (150), two-source (20) and held-out (90) sets.
const BENCHMARK_COUNT = 260;
const KG_COUNT = 20;
const BENCHMARK_COMMIT = 'a009cad';
const RUNS = 'evaluation/core/runs.csv';
const REPLIES = 'evaluation/core/replies.jsonl';
const QUESTION_FILES = ['questions.csv', 'questions_two_source.csv', 'questions_heldout.csv']
  .map((f) => `evaluation/core/${f}`);
const NOT_IN_CSV = ['citations', 'chart', 'trace'];
const COPIED_INPUTS = ['evaluation', 'data_pipeline/reference', 'frontend/explorer', 'README.md'];

const tempDirs = [];
afterEach(() => {
  vi.restoreAllMocks();
  for (const d of tempDirs.splice(0)) fs.rmSync(d, { recursive: true, force: true });
});

function copyInputs() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'recorded-test-'));
  tempDirs.push(dir);
  for (const rel of COPIED_INPUTS) {
    fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true });
    fs.cpSync(path.join(ROOT, rel), path.join(dir, rel), { recursive: true });
  }
  return dir;
}

function read(rel) { return fs.readFileSync(path.join(ROOT, rel), 'utf-8'); }

function jsonl(rel, root = ROOT) {
  return fs.readFileSync(path.join(root, rel), 'utf-8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
}

function liveKgRows() {
  return jsonl('evaluation/kg/outcomes.jsonl').filter((r) => r.level === 'live' && r.arm === 'kg_on');
}

function expectedKgQuestion(row) {
  const [relation, ticker, index] = row.question_id.split(':');
  const src = read('evaluation/kg/questions.py');
  const block = src.split(`"${relation}": (`)[1].split(')')[0];
  const template = [...block.matchAll(/"([^"]+)"/g)].map((m) => m[1])[Number(index)];
  const line = read('data_pipeline/reference/tickers.csv').split(/\r?\n/).find((l) => l.startsWith(`${ticker},`));
  return template.replace('{name}', line.split(',')[1]);
}

const built = buildRecorded(ROOT);
const byGroup = (g) => built.answers.filter((a) => a.group === g);

describe('buildRecorded on the repository', () => {
  it('holds 4 samples, 260 benchmark rows and 20 kg rows with unique ids', () => {
    expect(byGroup('sample')).toHaveLength(SAMPLE_COUNT);
    expect(byGroup('benchmark')).toHaveLength(BENCHMARK_COUNT);
    expect(byGroup('kg')).toHaveLength(KG_COUNT);
    expect(built.answers).toHaveLength(SAMPLE_COUNT + BENCHMARK_COUNT + KG_COUNT);
    expect(new Set(built.answers.map((a) => a.id)).size).toBe(built.answers.length);
  });

  it('sample answers carry citation texts and the trace they were recorded with', () => {
    for (const a of byGroup('sample')) {
      expect(a.id.startsWith('sample:')).toBe(true);
      expect(a.citations.length).toBeGreaterThan(0);
      for (const c of a.citations) expect(c.text.length).toBeGreaterThan(0);
      expect(a.trace.length).toBeGreaterThan(0);
      expect(a.not_recorded).toEqual([]);
    }
  });

  it('sample replies, recorded from the live system, pass the answer shape check the live page applies', () => {
    const dir = path.join(ROOT, 'frontend', 'explorer', 'samples');
    const files = fs.readdirSync(dir).filter((f) => f.endsWith('.json'));
    expect(files).toHaveLength(SAMPLE_COUNT);
    for (const f of files) {
      const body = JSON.parse(JSON.parse(fs.readFileSync(path.join(dir, f), 'utf-8')).body);
      expect(asAskResponse(body), f).toBe(body);
    }
  });

  it('benchmark replies, recorded beside each run row, pass the answer shape check the live page applies', () => {
    const lines = jsonl(REPLIES).filter((l) => l.arm === 'system');
    expect(lines).toHaveLength(BENCHMARK_COUNT);
    for (const l of lines) expect(asAskResponse(l.reply), l.id).toBe(l.reply);
  });

  it('benchmark answers carry the full reply of their pair in replies.jsonl and name their commit', () => {
    const replies = new Map(jsonl(REPLIES).filter((l) => l.arm === 'system').map((l) => [`core:${l.id}`, l.reply]));
    for (const a of byGroup('benchmark')) {
      const reply = replies.get(a.id);
      expect(reply, a.id).toBeDefined();
      expect(a.source).toBe(REPLIES);
      expect([a.answer, a.outcome, a.route, a.warnings, a.latency_ms])
        .toEqual([reply.answer, reply.outcome, reply.route, reply.warnings, reply.latency_ms]);
      expect([a.citations, a.chart, a.trace]).toEqual([reply.citations, reply.chart, reply.trace]);
      expect(a.cited_ids).toEqual(reply.citations.map((c) => c.id));
      expect(a.not_recorded).toEqual([]);
      expect(a.commit).toBe(BENCHMARK_COMMIT);
    }
    expect(byGroup('benchmark').some((a) => a.chart !== null)).toBe(true);
  });

  it('benchmark questions come from whichever set file holds the id', () => {
    const questions = new Map(QUESTION_FILES.flatMap((f) => parseCsv(read(f)).map((q) => [`core:${q.id}`, q])));
    for (const a of byGroup('benchmark')) {
      expect(a.question, a.id).toBe(questions.get(a.id).question);
      expect(a.ticker, a.id).toBe(questions.get(a.id).ticker || null);
    }
    const kinds = new Set(byGroup('benchmark').map((a) => a.kind));
    expect(kinds).toEqual(new Set(['tenk', 'sql', 'anomaly', 'two_source', 'heldout_sql', 'heldout_anomaly']));
  });

  it('a kg answer has the formatted question and the commit of the live run', () => {
    const row = liveKgRows()[0];
    const answer = built.answers.find((a) => a.id === `kg:${row.question_id}`);
    expect(answer).toBeDefined();
    expect(answer.question).toBe(expectedKgQuestion(row));
    const sha = JSON.parse(read('evaluation/kg/outcomes.run.json')).live.code_version;
    for (const a of byGroup('kg')) expect(a.commit).toBe(sha);
  });

  it('limits come from the README without Markdown markers', () => {
    expect(built.limits[0].title.startsWith('Synthetic ERP data')).toBe(true);
    for (const l of built.limits) {
      expect(l.title).not.toContain('**');
      expect(l.text).not.toContain('**');
    }
  });

  it('is deterministic', () => {
    expect(buildRecorded(ROOT)).toEqual(built);
  });

  it('matches the committed src/data/recorded.json', () => {
    expect(JSON.parse(fs.readFileSync(RECORDED_JSON, 'utf-8'))).toEqual(JSON.parse(JSON.stringify(built)));
  });
});

describe('a missing input', () => {
  const runsCsv = /evaluation[\\/]core[\\/]runs\.csv/;

  it('makes buildRecorded throw and name the file', () => {
    const dir = copyInputs();
    fs.rmSync(path.join(dir, 'evaluation', 'core', 'runs.csv'));
    expect(() => buildRecorded(dir)).toThrow(runsCsv);
  });

  it('makes main print the cannot-read line and return 1', () => {
    const dir = copyInputs();
    fs.rmSync(path.join(dir, 'evaluation', 'core', 'runs.csv'));
    const sinks = [vi.spyOn(console, 'log'), vi.spyOn(console, 'error'), vi.spyOn(console, 'warn')]
      .map((s) => s.mockImplementation(() => undefined));
    const err = vi.spyOn(process.stderr, 'write').mockImplementation(() => true);
    const out = vi.spyOn(process.stdout, 'write').mockImplementation(() => true);
    const code = main(dir);
    const printed = [...sinks.flatMap((s) => s.mock.calls), ...err.mock.calls, ...out.mock.calls].flat().join('\n');
    expect(code).toBe(1);
    expect(printed).toMatch(/recorded: cannot read .*evaluation[\\/]core[\\/]runs\.csv/);
  });
});

describe('main on damaged inputs', () => {
  function runMain(dir) {
    const err = vi.spyOn(process.stderr, 'write').mockImplementation(() => true);
    vi.spyOn(process.stdout, 'write').mockImplementation(() => true);
    return { code: main(dir), lines: err.mock.calls.map((c) => String(c[0])) };
  }
  const sampleOf = (dir) => path.join(dir, 'frontend', 'explorer', 'samples', 'tenk-apple-net-sales.json');

  it('writes the file and returns 0 on good inputs', () => {
    const dir = copyInputs();
    fs.mkdirSync(path.join(dir, 'frontend', 'web', 'src', 'data'), { recursive: true });
    expect(runMain(dir)).toEqual({ code: 0, lines: [] });
    expect(JSON.parse(fs.readFileSync(path.join(dir, 'frontend/web/src/data/recorded.json'), 'utf-8')).answers)
      .toHaveLength(SAMPLE_COUNT + BENCHMARK_COUNT + KG_COUNT);
  });

  it('names the write failure and its code instead of an input file', () => {
    const dir = copyInputs();
    fs.mkdirSync(path.join(dir, 'frontend', 'web', 'src', 'data', 'recorded.json'), { recursive: true });
    const { code, lines } = runMain(dir);
    expect(code).toBe(1);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatch(/^recorded: cannot write src\/data\/recorded\.json \(\w+\)\n$/);
  });

  it('carries the trace of a sample reply as recorded, and lists the trace as not recorded for a reply without one', () => {
    const dir = copyInputs();
    const trace = [{ step: 'plan', ms: 900, status: 'ok' }, { step: 'rag', ms: 0, status: 'skipped' }];
    const file = sampleOf(dir);
    const sample = JSON.parse(fs.readFileSync(file, 'utf-8'));
    fs.writeFileSync(file, JSON.stringify({ ...sample, body: JSON.stringify({ ...JSON.parse(sample.body), trace }) }));
    const answer = buildRecorded(dir).answers.find((x) => x.id === 'sample:tenk-apple-net-sales');
    expect(answer.trace).toEqual(trace);
    expect(answer.not_recorded).toEqual([]);
    const { trace: _, ...untraced } = JSON.parse(sample.body);
    fs.writeFileSync(file, JSON.stringify({ ...sample, body: JSON.stringify(untraced) }));
    const plain = buildRecorded(dir).answers.find((x) => x.id === 'sample:tenk-apple-net-sales');
    expect(plain).not.toHaveProperty('trace');
    expect(plain.not_recorded).toEqual(['trace']);
  });

  it('says a sample is not valid JSON', () => {
    const dir = copyInputs();
    fs.writeFileSync(sampleOf(dir), 'not json');
    const { code, lines } = runMain(dir);
    expect(code).toBe(1);
    expect(lines).toEqual(['recorded: frontend/explorer/samples/tenk-apple-net-sales.json is not valid JSON\n']);
  });

  it('says which field a sample lacks, in one line', () => {
    const dir = copyInputs();
    const sample = JSON.parse(fs.readFileSync(sampleOf(dir), 'utf-8'));
    delete sample.recorded_at;
    fs.writeFileSync(sampleOf(dir), JSON.stringify(sample));
    const { code, lines } = runMain(dir);
    expect(code).toBe(1);
    expect(lines).toEqual(['recorded: frontend/explorer/samples/tenk-apple-net-sales.json has no recorded_at\n']);
  });

  function expectOneLine(dir, line) {
    const { code, lines } = runMain(dir);
    expect(code).toBe(1);
    expect(lines).toEqual([`${line}\n`]);
  }

  function rewrite(dir, rel, change) {
    const file = path.join(dir, rel);
    fs.writeFileSync(file, change(fs.readFileSync(file, 'utf-8')));
  }

  it('names a sample whose body is JSON null', () => {
    const dir = copyInputs();
    rewrite(dir, 'frontend/explorer/samples/tenk-apple-net-sales.json',
      (t) => JSON.stringify({ ...JSON.parse(t), body: 'null' }));
    expectOneLine(dir, 'recorded: frontend/explorer/samples/tenk-apple-net-sales.json has an unexpected shape');
  });

  it.each(['evaluation/kg/outcomes.jsonl', REPLIES])('names %s when a line is JSON null', (rel) => {
    const dir = copyInputs();
    rewrite(dir, rel, (t) => `null\n${t}`);
    expectOneLine(dir, `recorded: ${rel} has an unexpected shape`);
  });

  it.each([
    ['- Code: retrieval level 1111111; live level 2222222 (development history)', '2222222'],
    ['- Code: 3333333', '3333333'],
  ])('takes the live-level commit of the kg results line %s', (line, sha) => {
    const dir = copyInputs();
    rewrite(dir, 'evaluation/kg/results.md', (t) => t.replace(/^- Code: .*$/m, line));
    const kg = buildRecorded(dir).answers.filter((a) => a.group === 'kg');
    expect(kg).toHaveLength(KG_COUNT);
    for (const a of kg) expect(a.commit).toBe(sha);
  });

  it('says replies.jsonl is not valid JSON', () => {
    const dir = copyInputs();
    rewrite(dir, REPLIES, (t) => `${t}{"id": cut off\n`);
    expectOneLine(dir, `recorded: ${REPLIES} is not valid JSON`);
  });

  it.each([
    ['evaluation/kg/questions.py', 'recorded: evaluation/kg/questions.py has no TEMPLATES block'],
    ['evaluation/kg/results.md', 'recorded: evaluation/kg/results.md has no "- Code:" line'],
    ['README.md', 'recorded: README.md has no "### Known limitations" section'],
  ])('says which block %s lacks, in one line', (rel, line) => {
    const dir = copyInputs();
    rewrite(dir, rel, () => 'nothing useful here');
    expectOneLine(dir, line);
  });

  it('names the question file when a run has no question', () => {
    const dir = copyInputs();
    const file = path.join(dir, 'evaluation', 'core', 'questions.csv');
    fs.writeFileSync(file, fs.readFileSync(file, 'utf-8').split(/\r?\n/)[0]);
    const { code, lines } = runMain(dir);
    expect(code).toBe(1);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatch(
      /^recorded: evaluation\/core\/runs\.csv: \S+ has no question in evaluation\/core\/questions\.csv, questions_two_source\.csv or questions_heldout\.csv\n$/,
    );
  });

  it('names the tickers file when a knowledge-graph ticker is not listed', () => {
    const dir = copyInputs();
    const ticker = liveKgRows()[0].question_id.split(':')[1];
    const file = path.join(dir, 'data_pipeline', 'reference', 'tickers.csv');
    const kept = fs.readFileSync(file, 'utf-8').split(/\r?\n/).filter((l) => !l.startsWith(`${ticker},`));
    fs.writeFileSync(file, kept.join(String.fromCharCode(10)));
    const { code, lines } = runMain(dir);
    expect(code).toBe(1);
    expect(lines).toEqual([`recorded: evaluation/kg/outcomes.jsonl: ${ticker} is not in data_pipeline/reference/tickers.csv\n`]);
  });
});

describe('a benchmark answer whose pair has no reply line of its last run row', () => {
  const firstSystemRow = (dir) => parseCsv(fs.readFileSync(path.join(dir, RUNS), 'utf-8')).find((r) => r.arm === 'system');
  const isPair = (l, row) => l.id === row.id && l.arm === 'system';
  const writeLines = (dir, lines) => fs.writeFileSync(path.join(dir, REPLIES), lines.map((l) => `${JSON.stringify(l)}\n`).join(''));
  const csvLine = (row) => `${Object.values(row).map((v) => `"${v.replaceAll('"', '""')}"`).join(',')}\n`;
  const list = (s) => (s === '' ? [] : s.split(';'));

  function expectCsvOnly(answer, row) {
    expect(answer).toMatchObject({
      source: RUNS, answer: row.answer, outcome: row.outcome, route: list(row.route), warnings: list(row.warnings),
      latency_ms: Number(row.latency_ms), citations: [], cited_ids: list(row.cited_ids), chart: null,
      not_recorded: NOT_IN_CSV,
    });
    expect(answer).not.toHaveProperty('trace');
  }

  it.each([
    ['no line', (lines, row) => lines.filter((l) => !isPair(l, row))],
    ['the line of an older ask', (lines, row) => lines.map((l) => (isPair(l, row) ? { ...l, started_at: '2026-01-01T00:00:00Z' } : l))],
    ['the line of other code', (lines, row) => lines.map((l) => (isPair(l, row) ? { ...l, code_version: 'abcdef0' } : l))],
    ['the line of an errored ask', (lines, row) => lines.map((l) => (isPair(l, row) ? { ...l, error: 'timeout', reply: null } : l))],
  ])('takes what runs.csv holds when replies.jsonl has %s', (_, change) => {
    const dir = copyInputs();
    const row = firstSystemRow(dir);
    writeLines(dir, change(jsonl(REPLIES, dir), row));
    expectCsvOnly(buildRecorded(dir).answers.find((a) => a.id === `core:${row.id}`), row);
  });

  it('answers a re-asked pair once, with its last row', () => {
    const dir = copyInputs();
    const row = firstSystemRow(dir);
    const later = { ...row, answer: 'LATER ANSWER TEXT', started_at: '2026-12-01T00:00:00Z' };
    fs.appendFileSync(path.join(dir, RUNS), csvLine(later));
    const answers = buildRecorded(dir).answers.filter((a) => a.id === `core:${row.id}`);
    expect(answers).toHaveLength(1);
    expectCsvOnly(answers[0], later);
    expect(answers[0].recorded_at).toBe('2026-12-01');
  });
});
