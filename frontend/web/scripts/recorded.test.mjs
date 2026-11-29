import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { asAskResponse } from '../src/lib/askShape.ts';
import { buildRecorded, main } from './recorded.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(here, '..', '..', '..');
const RECORDED_JSON = path.resolve(here, '..', 'src', 'data', 'recorded.json');
const SAMPLE_COUNT = 4;
const BENCHMARK_COUNT = 150;
const KG_COUNT = 20;
const BENCHMARK_COMMIT = '688a60a';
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

function liveKgRows() {
  return read('evaluation/kg/outcomes.jsonl').split('\n').filter(Boolean).map((l) => JSON.parse(l))
    .filter((r) => r.level === 'live' && r.arm === 'kg_on');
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
  it('holds 4 samples, 150 benchmark rows and 20 kg rows with unique ids', () => {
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

  it('benchmark answers say what the CSV lacks and name their commit', () => {
    for (const a of byGroup('benchmark')) {
      expect(a.id.startsWith('core:')).toBe(true);
      expect(a.not_recorded).toEqual(expect.arrayContaining(['citations', 'chart', 'trace']));
      expect(a.commit).toBe(BENCHMARK_COMMIT);
    }
  });

  it('a kg answer has the formatted question and the results.md commit', () => {
    const row = liveKgRows()[0];
    const answer = built.answers.find((a) => a.id === `kg:${row.question_id}`);
    expect(answer).toBeDefined();
    expect(answer.question).toBe(expectedKgQuestion(row));
    const sha = /^- Code: ([0-9a-f]+)/m.exec(read('evaluation/kg/results.md'))[1];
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

  it('names the outcomes file when a line is JSON null', () => {
    const dir = copyInputs();
    rewrite(dir, 'evaluation/kg/outcomes.jsonl', (t) => `null\n${t}`);
    expectOneLine(dir, 'recorded: evaluation/kg/outcomes.jsonl has an unexpected shape');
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
    expect(lines[0]).toMatch(/^recorded: evaluation\/core\/runs\.csv: \S+ has no question in evaluation\/core\/questions\.csv\n$/);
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
