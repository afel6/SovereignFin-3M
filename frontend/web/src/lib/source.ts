// Where the page gets its data: the local server when it answers /health, else the inlined snapshot.
import snapshotText from '@/data/snapshot.json?raw';
import recordedText from '@/data/recorded.json?raw';
import { asAskResponse } from '@/lib/askShape';
import { fetchJson, MSG } from '@/lib/http';
import type { AskResponse, CompanyShape, HealthReply, Recorded, ShapeName, Shapes, Snapshot } from '@/lib/types';

export { MSG };
export type Mode = 'live' | 'recorded';
/** Why a recorded page runs on its snapshot: opened from disk, at the local server's address, or at another one. */
export type RecordedReason = 'disk' | 'local' | 'elsewhere';
/** /health checks Qdrant (up to 5 s, rag_engine/store.py QUERY_TIMEOUT_S) and then Postgres (up to 2 s,
 * orchestrator/app.py POSTGRES_CONNECT_TIMEOUT_S) one after the other, so a degraded reply can take 7 s. */
const SERVER_HEALTH_WAIT_MS = 7000;
const HEALTH_MARGIN_MS = 1000;
export const HEALTH_TIMEOUT_MS = SERVER_HEALTH_WAIT_MS + HEALTH_MARGIN_MS;
export const DASHBOARD_TIMEOUT_MS = 15_000;
export const ASK_TIMEOUT_MS = 95_000;
export const MAX_QUESTION_CHARS = 2000;

export const SNAPSHOT: Snapshot = JSON.parse(snapshotText) as Snapshot;
export const RECORDED: Recorded = JSON.parse(recordedText) as Recorded;

export interface Probe { mode: Mode; health: HealthReply | null }
export interface Sourced<T> { data: T; origin: 'live' | 'recorded'; error: string | null }
export type CompanyResult = Sourced<CompanyShape> | { data: null; origin: 'live' | 'recorded'; error: string };
export type AskResult = { ok: true; reply: AskResponse } | { ok: false; error: string };

const UP_DOWN = ['up', 'down'];
const COMPONENTS = ['llm', 'qdrant', 'postgres'] as const;

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function asHealth(data: unknown): HealthReply | null {
  if (!isRecord(data)) return null;
  if (data.status !== 'ok' && data.status !== 'degraded') return null;
  const parts = data.components;
  if (!isRecord(parts)) return null;
  for (const name of COMPONENTS) {
    const state = parts[name];
    if (typeof state !== 'string' || !UP_DOWN.includes(state)) return null;
  }
  return data as unknown as HealthReply;
}

const recordedProbe = (): Probe => ({ mode: 'recorded', health: null });
/** A page opened from disk has no server beside it: asking would only log a blocked request. */
export const FROM_DISK = 'file:';
const WEB_PROTOCOLS = ['http:', 'https:'];
/** The hosts the local server answers (orchestrator/app.py ALLOWED_HOSTS). */
const LOCAL_HOSTS = ['127.0.0.1', 'localhost'];

/** Read from the page's address, as probeHealth reads it: only a page opened from disk asks no server. */
export function recordedReason(): RecordedReason {
  const { protocol, hostname } = window.location;
  if (protocol === FROM_DISK) return 'disk';
  return WEB_PROTOCOLS.includes(protocol) && LOCAL_HOSTS.includes(hostname) ? 'local' : 'elsewhere';
}

export async function probeHealth(): Promise<Probe> {
  if (recordedReason() === 'disk') return recordedProbe();
  const res = await fetchJson('/health', { method: 'GET' }, HEALTH_TIMEOUT_MS);
  const health = res.ok ? asHealth(res.data) : null;
  return health ? { mode: 'live', health } : recordedProbe();
}

export async function detectMode(): Promise<Mode> {
  return (await probeHealth()).mode;
}

export async function getShape<N extends ShapeName>(name: N, mode: Mode): Promise<Sourced<Shapes[N]>> {
  const recorded = { data: SNAPSHOT[name], origin: 'recorded' as const };
  if (mode === 'recorded') return { ...recorded, error: null };
  const res = await fetchJson(`/api/dashboard/${name}`, { method: 'GET' }, DASHBOARD_TIMEOUT_MS);
  if (res.ok) return { data: res.data as Shapes[N], origin: 'live', error: null };
  return { ...recorded, error: res.error };
}

function snapshotCompany(ticker: string): CompanyShape | null {
  return Object.hasOwn(SNAPSHOT.companies, ticker) ? SNAPSHOT.companies[ticker] : null;
}

export async function getCompany(ticker: string, mode: Mode, signal?: AbortSignal): Promise<CompanyResult> {
  const saved = snapshotCompany(ticker);
  if (mode === 'recorded') {
    return saved
      ? { data: saved, origin: 'recorded', error: null }
      : { data: null, origin: 'recorded', error: MSG.notRecordedCompany };
  }
  const url = `/api/dashboard/company/${encodeURIComponent(ticker)}`;
  const res = await fetchJson(url, { method: 'GET' }, DASHBOARD_TIMEOUT_MS, signal);
  if (res.ok) return { data: res.data as CompanyShape, origin: 'live', error: null };
  return saved
    ? { data: saved, origin: 'recorded', error: res.error }
    : { data: null, origin: 'recorded', error: res.error };
}

/** The request of /ask (and of /ask/stream, which takes the same body). */
export function askInit(question: string, threadId: string): RequestInit {
  return {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, mode: 'cloud', thread_id: threadId }),
  };
}

export async function ask(question: string, threadId: string, signal?: AbortSignal): Promise<AskResult> {
  const res = await fetchJson('/ask', askInit(question, threadId), ASK_TIMEOUT_MS, signal);
  if (!res.ok) return { ok: false, error: res.error };
  const reply = asAskResponse(res.data);
  return reply === null ? { ok: false, error: MSG.unreadable } : { ok: true, reply };
}

export function questionProblem(question: string): string | null {
  const trimmed = question.trim();
  if (trimmed === '') return MSG.empty;
  return trimmed.length > MAX_QUESTION_CHARS ? MSG.tooLong : null;
}
