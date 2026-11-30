// /ask replies for the shape check: one that has every field the page reads, and valid JSON of the wrong shape.
import type { AskResponse } from '@/lib/types';

export const FULL_REPLY: AskResponse = {
  answer: 'Apple pays two vendors late [1].',
  outcome: 'answered',
  citations: [{ id: 'sql:1', source: 'sql', ticker: 'AAPL', text: 'Vendor A, 3 late payments' }],
  chart: { chart_type: 'bar', title: 'Late payments', x_field: 'vendor', y_fields: ['late'], data: [{ vendor: 'A', late: 3, note: null }] },
  route: ['sql'],
  latency_ms: 1200,
  mode: 'cloud',
  warnings: ['Synthetic data.'],
  trace: [{ step: 'plan', ms: 900, status: 'ok' }, { step: 'rag', ms: 0, status: 'skipped' }],
};

function without(key: keyof AskResponse): Record<string, unknown> {
  return Object.fromEntries(Object.entries(FULL_REPLY).filter(([k]) => k !== key));
}

/** Replies the page can draw: the full one, one with no trace key, a null chart, and keys it does not read. */
export const READABLE: [string, unknown][] = [
  ['every field', FULL_REPLY],
  ['no trace key', without('trace')],
  ['a null chart and a citation with no ticker', { ...FULL_REPLY, chart: null, citations: [{ ...FULL_REPLY.citations[0], ticker: null }] }],
  ['keys the page does not read', { ...FULL_REPLY, extra: { nested: true } }],
];

/** Valid JSON the page cannot draw: each breaks one field the answer card reads. */
export const WRONG_SHAPES: [string, unknown][] = [
  ['an object with none of the fields', { unexpected: true }],
  ['null', null],
  ['a list', [FULL_REPLY]],
  ['no route', without('route')],
  ['no citations', without('citations')],
  ['no warnings', without('warnings')],
  ['a trace that is not a list', { ...FULL_REPLY, trace: 'not-a-list' }],
  ['trace null (a reply without a trace has no trace key)', { ...FULL_REPLY, trace: null }],
  ['an outcome outside the enum', { ...FULL_REPLY, outcome: 'maybe' }],
  ['an answer that is not text', { ...FULL_REPLY, answer: 42 }],
  ['a latency that is not an integer', { ...FULL_REPLY, latency_ms: '1200' }],
  ['a route item outside the enum', { ...FULL_REPLY, route: ['web'] }],
  ['a citation that is null', { ...FULL_REPLY, citations: [null] }],
  ['a citation with no text', { ...FULL_REPLY, citations: [{ id: 'sql:1', source: 'sql', ticker: null }] }],
  ['a chart with only its type', { ...FULL_REPLY, chart: { chart_type: 'bar' } }],
  ['a chart cell that is a list', { ...FULL_REPLY, chart: { ...FULL_REPLY.chart, data: [{ vendor: ['A'] }] } }],
  ['a warning that is not text', { ...FULL_REPLY, warnings: [{}] }],
  ['a trace step with no fields', { ...FULL_REPLY, trace: [{}] }],
  ['a trace step with negative ms', { ...FULL_REPLY, trace: [{ step: 'plan', ms: -1, status: 'ok' }] }],
];
