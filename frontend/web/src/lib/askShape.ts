// The /ask reply crosses the network: it is checked against the AskResponse fields this page reads
// (orchestrator/api_contract.py, docs/contracts.md) before a card draws it. Keys the page does not read are not checked.
import type { AskResponse } from '@/lib/types';

const SOURCES = ['rag', 'sql', 'anomaly', 'kg'] as const;
const OUTCOMES = ['answered', 'not_found', 'refused', 'clarify'] as const;
const CHART_TYPES = ['bar', 'line', 'pie', 'table'] as const;
const STEPS = ['plan', 'rag', 'sql', 'anomaly', 'kg', 'write', 'check', 'chart'] as const;
const STATUSES = ['ok', 'skipped', 'failed'] as const;

type Check = (v: unknown) => boolean;

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
const isString: Check = (v) => typeof v === 'string';
const isInt: Check = (v) => Number.isInteger(v);
const oneOf = (values: readonly string[]): Check => (v) => typeof v === 'string' && values.includes(v);
const listOf = (item: Check): Check => (v) => Array.isArray(v) && v.every(item);
const orNull = (check: Check): Check => (v) => v === null || check(v);
/** A key that may be left out; when it is there, `check` holds (null included: it must pass `check`). */
const optional = (check: Check): Check => (v) => v === undefined || check(v);
const fields = (shape: Record<string, Check>): Check => (v) =>
  isRecord(v) && Object.entries(shape).every(([key, check]) => check(Object.hasOwn(v, key) ? v[key] : undefined));

const isChartValue: Check = (v) => v === null || typeof v === 'string' || typeof v === 'number';
const CITATION = fields({ id: isString, source: oneOf(SOURCES), ticker: orNull(isString), text: isString });
const CHART = fields({
  chart_type: oneOf(CHART_TYPES), title: isString, x_field: orNull(isString), y_fields: listOf(isString),
  data: listOf((row) => isRecord(row) && Object.values(row).every(isChartValue)),
});
const TRACE_STEP = fields({ step: oneOf(STEPS), ms: (v) => isInt(v) && (v as number) >= 0, status: oneOf(STATUSES) });

// A reply with no trace has no "trace" key at all; the server never sends trace null.
const ASK_RESPONSE = fields({
  answer: isString, outcome: oneOf(OUTCOMES), route: listOf(oneOf(SOURCES)), citations: listOf(CITATION),
  chart: orNull(CHART), latency_ms: isInt, warnings: listOf(isString), trace: optional(listOf(TRACE_STEP)),
});

/** The reply when it has every field the page reads in the shape AskResponse gives it, else null. */
export function asAskResponse(value: unknown): AskResponse | null {
  return ASK_RESPONSE(value) ? (value as AskResponse) : null;
}
