import { afterEach, describe, expect, it, vi } from 'vitest';
import { OK } from '@/test/live';
import { READABLE, WRONG_SHAPES } from '@/test/askShapes';
import { installFakeFetch } from '@/test/fakeFetch';
import {
  ASK_TIMEOUT_MS, HEALTH_TIMEOUT_MS, MSG, SNAPSHOT, ask, detectMode, getCompany, getShape, probeHealth, questionProblem,
  recordedReason,
} from '@/lib/source';
import { atUrl } from '@/test/pageUrl';
import type { AskResponse, HealthReply } from '@/lib/types';

const DEGRADED: HealthReply = { status: 'degraded', components: { llm: 'up', qdrant: 'up', postgres: 'down' } };
const REPLY: AskResponse = {
  answer: 'Apple sold things [1].', outcome: 'answered', citations: [], chart: null, route: ['rag'],
  latency_ms: 10, mode: 'cloud', warnings: [],
};
const RECORDED_PROBE = { mode: 'recorded', health: null };
const SLOW_MS = HEALTH_TIMEOUT_MS + 100;

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

async function probeWith(status: number, body: unknown, text?: string) {
  const fake = installFakeFetch();
  const p = probeHealth();
  const call = await fake.call(0);
  const reply = call.respond(status);
  if (text !== undefined) reply.bodyText(text); else reply.body(body);
  return { fake, result: await p };
}

describe('probeHealth', () => {
  it.each([[OK], [DEGRADED]])('200 with a valid health body is live with that health', async (h) => {
    const { result } = await probeWith(200, h);
    expect(result).toEqual({ mode: 'live', health: h });
  });

  it('asks nothing from a page opened from disk: there is no server to ask, so it is recorded at once', async () => {
    const fake = installFakeFetch();
    await atUrl('file:///C:/app/dist/index.html', async () => {
      expect(await probeHealth()).toEqual(RECORDED_PROBE);
      expect(fake.calls).toHaveLength(0);
    });
  });

  it.each([
    ['file:///C:/app/dist/index.html', 'disk'],
    ['http://127.0.0.1:8000/app', 'local'],
    ['http://localhost:5173/', 'local'],
    ['https://example.org/app', 'elsewhere'],
    ['http://192.168.1.5:8000/app', 'elsewhere'],
  ])('says why a page at %s runs recorded: %s', async (url, why) => {
    expect(await atUrl(url, recordedReason)).toBe(why);
  });

  it('asks exactly /health', async () => {
    const { fake } = await probeWith(200, OK);
    expect(fake.calls[0].url).toBe('/health');
  });

  it.each([
    ['html text', undefined, '<html>hi</html>'],
    ['another shape', { status: 'up' }, undefined],
    ['missing components', { status: 'ok' }, undefined],
    ['unknown component value', { status: 'ok', components: { llm: 'maybe', qdrant: 'up', postgres: 'up' } }, undefined],
    ['one component missing', { status: 'ok', components: { llm: 'up', qdrant: 'up' } }, undefined],
    ['bad status word', { status: 'fine', components: OK.components }, undefined],
  ])('200 with %s is recorded', async (_n, body, text) => {
    const { result } = await probeWith(200, body, text);
    expect(result).toEqual(RECORDED_PROBE);
  });

  it.each([[500], [404]])('status %i is recorded even with a valid body', async (s) => {
    const { result } = await probeWith(s, OK);
    expect(result).toEqual(RECORDED_PROBE);
  });

  it('a rejected fetch is recorded', async () => {
    const fake = installFakeFetch();
    const p = probeHealth();
    (await fake.call(0)).fail();
    expect(await p).toEqual(RECORDED_PROBE);
  });

  it('headers that never arrive: recorded once the limit passes, and the request is aborted', async () => {
    vi.useFakeTimers();
    const fake = installFakeFetch();
    const p = probeHealth();
    const call = await fake.call(0);
    await vi.advanceTimersByTimeAsync(HEALTH_TIMEOUT_MS);
    expect(call.aborted).toBe(true);
    expect(await p).toEqual(RECORDED_PROBE);
  });

  it('a body that never arrives is cut off at the limit (the timer stays set until the body is read)', async () => {
    vi.useFakeTimers();
    const fake = installFakeFetch();
    const p = probeHealth();
    const call = await fake.call(0);
    call.respond(200);
    await vi.advanceTimersByTimeAsync(HEALTH_TIMEOUT_MS);
    expect(call.aborted).toBe(true);
    expect(await p).toEqual(RECORDED_PROBE);
  });

  it('a body that completes after the limit by the monotonic clock is not used', async () => {
    let now = 0;
    vi.spyOn(performance, 'now').mockImplementation(() => now);
    const fake = installFakeFetch();
    const p = probeHealth();
    const call = await fake.call(0);
    const reply = call.respond(200);
    now = SLOW_MS;
    reply.body(OK);
    expect(await p).toEqual(RECORDED_PROBE);
  });

  it('a degraded health that arrives after the server waited its full 2 s for a down Postgres is live', async () => {
    // orchestrator/app.py waits POSTGRES_CONNECT_TIMEOUT_S = 2 s; with Postgres down on Windows /health answers in 2.03 s.
    const POSTGRES_DOWN_HEALTH_MS = 2100;
    vi.useFakeTimers();
    let now = 0;
    vi.spyOn(performance, 'now').mockImplementation(() => now);
    const fake = installFakeFetch();
    const p = probeHealth();
    const call = await fake.call(0);
    await vi.advanceTimersByTimeAsync(POSTGRES_DOWN_HEALTH_MS);
    now = POSTGRES_DOWN_HEALTH_MS;
    call.respond(200).body(DEGRADED);
    expect(await p).toEqual({ mode: 'live', health: DEGRADED });
  });

  it('a degraded health that arrives after the server waited out both its Qdrant and its Postgres limits is live', async () => {
    // /health checks Qdrant (rag_engine/store.py QUERY_TIMEOUT_S = 5 s), then Postgres (2 s), one after the other.
    const BOTH_DOWN_HEALTH_MS = 7100;
    const bothDown: HealthReply = { status: 'degraded', components: { llm: 'up', qdrant: 'down', postgres: 'down' } };
    vi.useFakeTimers();
    let now = 0;
    vi.spyOn(performance, 'now').mockImplementation(() => now);
    const fake = installFakeFetch();
    const p = probeHealth();
    const call = await fake.call(0);
    await vi.advanceTimersByTimeAsync(BOTH_DOWN_HEALTH_MS);
    now = BOTH_DOWN_HEALTH_MS;
    call.respond(200).body(bothDown);
    expect(await p).toEqual({ mode: 'live', health: bothDown });
  });

  it('detectMode returns the mode', async () => {
    const fake = installFakeFetch();
    const p = detectMode();
    (await fake.call(0)).respond(200).body(DEGRADED);
    expect(await p).toBe('live');
  });
});

describe('getShape', () => {
  it('recorded mode returns the snapshot and sends nothing', async () => {
    const fake = installFakeFetch();
    const r = await getShape('summary', 'recorded');
    expect(r).toEqual({ data: SNAPSHOT.summary, origin: 'recorded', error: null });
    expect(fake.calls).toHaveLength(0);
  });

  it('live 200 returns the body as live', async () => {
    const fake = installFakeFetch();
    const p = getShape('kg', 'live');
    const call = await fake.call(0);
    expect(call.url).toBe('/api/dashboard/kg');
    call.respond(200).body({ nodes: [], edges: [] });
    expect(await p).toEqual({ data: { nodes: [], edges: [] }, origin: 'live', error: null });
  });

  it('live 503 falls back to the snapshot with the server detail', async () => {
    const fake = installFakeFetch();
    const p = getShape('data', 'live');
    (await fake.call(0)).respond(503).body({ detail: 'Postgres unavailable' });
    const r = await p;
    expect(r.origin).toBe('recorded');
    expect(r.data).toStrictEqual(SNAPSHOT.data);
    expect(r.error).toBe('Postgres unavailable');
  });

  it('live 503 with a non-JSON body says unreadable', async () => {
    const fake = installFakeFetch();
    const p = getShape('data', 'live');
    (await fake.call(0)).respond(503).bodyText('<html>bad gateway</html>');
    const r = await p;
    expect(r.error).toBe(MSG.unreadable);
    expect(r.data).toStrictEqual(SNAPSHOT.data);
  });
});

describe('getCompany', () => {
  it('recorded mode with an unknown ticker has no data', async () => {
    installFakeFetch();
    expect(await getCompany('NOPE', 'recorded')).toEqual({ data: null, origin: 'recorded', error: MSG.notRecordedCompany });
  });

  it('recorded mode returns the snapshot company', async () => {
    const t = Object.keys(SNAPSHOT.companies)[0];
    const r = await getCompany(t, 'recorded');
    expect(r.data).toEqual(SNAPSHOT.companies[t]);
    expect(r.origin).toBe('recorded');
  });

  it('live 404 reports the server detail', async () => {
    const fake = installFakeFetch();
    const p = getCompany('NOPE', 'live');
    const call = await fake.call(0);
    expect(call.url).toBe('/api/dashboard/company/NOPE');
    call.respond(404).body({ detail: 'Unknown company' });
    const r = await p;
    expect(r.data).toBeNull();
    expect(r.error).toBe('Unknown company');
  });
});

async function askWith(status: number, body: unknown, headers: Record<string, string> = {}, text?: string) {
  const fake = installFakeFetch();
  const p = ask('How much?', 't-1');
  const reply = (await fake.call(0)).respond(status, headers);
  if (text !== undefined) reply.bodyText(text); else reply.body(body);
  return p;
}

describe('ask', () => {
  it('posts the question exactly as typed', async () => {
    const fake = installFakeFetch();
    const p = ask('  Revenue?  ', 'thread-9');
    const call = await fake.call(0);
    expect(call.url).toBe('/ask');
    expect(call.init?.method).toBe('POST');
    expect(new Headers(call.init?.headers).get('content-type')).toBe('application/json');
    expect(call.init?.body).toBe(JSON.stringify({ question: '  Revenue?  ', mode: 'cloud', thread_id: 'thread-9' }));
    call.respond(200).body(REPLY);
    await p;
  });

  it('200 is an ok reply', async () => {
    expect(await askWith(200, REPLY)).toEqual({ ok: true, reply: REPLY });
  });

  it.each(WRONG_SHAPES)('a 200 body of the wrong shape is unreadable: %s', async (_, body) => {
    expect(await askWith(200, body)).toEqual({ ok: false, error: MSG.unreadable });
  });

  it.each(READABLE)('a 200 body with %s is an ok reply', async (_, body) => {
    expect(await askWith(200, body)).toEqual({ ok: true, reply: body });
  });

  it.each([
    ['20', 'LLM unavailable (try again in 20 seconds)'],
    ['1', 'LLM unavailable (try again in 1 second)'],
    ['2.5', 'LLM unavailable'],
    ['soon', 'LLM unavailable'],
  ])('503 with Retry-After %s', async (ra, msg) => {
    expect(await askWith(503, { detail: 'LLM unavailable' }, { 'Retry-After': ra })).toEqual({ ok: false, error: msg });
  });

  it('503 without Retry-After shows the detail alone', async () => {
    expect(await askWith(503, { detail: 'Qdrant unavailable' })).toEqual({ ok: false, error: 'Qdrant unavailable' });
  });

  it.each([
    [413, { detail: 'Request body too large' }, MSG.tooLarge],
    [422, { detail: [{ type: 'x', loc: [], msg: 'm' }] }, MSG.invalid],
    [500, { detail: 'Internal error' }, MSG.internal],
    [418, { detail: 'teapot' }, 'The server answered with status 418.'],
  ])('status %i', async (s, body, msg) => {
    expect(await askWith(s, body)).toEqual({ ok: false, error: msg });
  });

  it.each([[200], [413], [422], [500], [503]])('an unparsable body with status %i is unreadable', async (s) => {
    expect(await askWith(s, null, {}, 'not json {')).toEqual({ ok: false, error: MSG.unreadable });
  });

  it('a rejected fetch is a network error', async () => {
    const fake = installFakeFetch();
    const p = ask('q', 't');
    (await fake.call(0)).fail();
    expect(await p).toEqual({ ok: false, error: MSG.network });
  });

  it('no reply within the limit is a timeout', async () => {
    vi.useFakeTimers();
    const fake = installFakeFetch();
    const p = ask('q', 't');
    const call = await fake.call(0);
    await vi.advanceTimersByTimeAsync(ASK_TIMEOUT_MS);
    expect(call.aborted).toBe(true);
    expect(await p).toEqual({ ok: false, error: MSG.timeout });
  });

  it('the caller signal stops the request', async () => {
    const fake = installFakeFetch();
    const ctl = new AbortController();
    const p = ask('q', 't', ctl.signal);
    const call = await fake.call(0);
    ctl.abort();
    expect(call.aborted).toBe(true);
    expect((await p).ok).toBe(false);
  });
});

describe('questionProblem', () => {
  it.each([[''], ['   ']])('%j is empty', (q) => expect(questionProblem(q)).toBe(MSG.empty));
  it('2000 characters are fine', () => expect(questionProblem('a'.repeat(2000))).toBeNull());
  it('2001 non-space characters are too long', () => expect(questionProblem('a'.repeat(2001))).toBe(MSG.tooLong));
  it('padding is not counted', () => expect(questionProblem('  x  ')).toBeNull());
});
