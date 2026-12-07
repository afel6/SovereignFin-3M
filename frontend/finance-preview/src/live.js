/* Live mode: served by the local server, the page asks it; on GitHub Pages or opened from disk it shows recorded answers */
const HEALTH_LIMIT_MS = 2000;
/* the app page's ask limit, frontend/web/src/lib/source.ts ASK_TIMEOUT_MS */
const ASK_LIMIT_MS = 95000;
const MAX_QUESTION_CHARS = 2000;
const MS_PER_SECOND = 1e3;
const THREAD_BYTES = 16;
const START_SERVER = 'uv run python -m orchestrator';
const LIVE_ADDRESS = 'http://127.0.0.1:8000/finance';
const HTTP = { ok: 200, notFound: 404, tooLarge: 413, invalid: 422, internal: 500, unavailable: 503 };
/* the app page's lines, frontend/web/src/lib/http.ts MSG */
const MSG = {
  unreadable: 'The server sent a reply this page cannot read.',
  network: 'The local server did not answer.',
  timeout: 'The local server took too long to answer.',
  tooLarge: 'The question is too long for the server.',
  invalid: 'The server could not read the question.',
  internal: 'The server hit an internal error.',
  empty: 'Type a question first.',
  tooLong: 'Questions can be at most 2,000 characters.',
};
const FROM_DISK = location.protocol === 'file:';
const ON_PAGES = location.hostname.endsWith('.github.io');
const ASKS_SERVER = ['http:', 'https:'].includes(location.protocol) && !ON_PAGES;
/* null while the health check runs, then true or false */
let live = null;
/* the app page beside this one: the server's /app, the Pages copy, or the built file next to this folder */
const appPage = hash => FROM_DISK ? '../web/dist/index.html' + hash : live ? '/app' + hash : '../app/' + hash;
const isRecord = v => typeof v === 'object' && v !== null && !Array.isArray(v);

/* the outcome of a whole reply by its status: 200 is the data, every other status its one line */
function byStatus(res, body) {
  const s = res.status, fail = error => ({ ok: false, error });
  if (s === HTTP.ok) return { ok: true, data: body };
  if (s === HTTP.tooLarge) return fail(MSG.tooLarge);
  if (s === HTTP.invalid) return fail(MSG.invalid);
  if (s === HTTP.internal) return fail(MSG.internal);
  if (s !== HTTP.unavailable && s !== HTTP.notFound) return fail(`The server answered with status ${s}.`);
  const detail = isRecord(body) ? body.detail : undefined, wait = res.headers.get('Retry-After');
  if (typeof detail !== 'string') return fail(MSG.unreadable);
  return fail(detail + (wait !== null && /^\d+$/.test(wait) ? ` (try again in ${wait} ${Number(wait) === 1 ? 'second' : 'seconds'})` : ''));
}

/* one request to the page's own server: a timer that aborts it and stays set until the whole reply is read, and the
   same limit on the monotonic clock, checked again once the reply is whole; a body that is not JSON is unreadable
   whatever its status */
async function request(path, init, limitMs, signal) {
  const ctl = new AbortController(), began = performance.now(), stop = () => ctl.abort();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; ctl.abort(); }, limitMs);
  if (signal) signal.addEventListener('abort', stop, { once: true });
  try {
    let res, text, body;
    try { res = await fetch(path, { ...init, signal: ctl.signal }); text = await res.text(); }
    catch { return { ok: false, error: timedOut ? MSG.timeout : MSG.network }; }
    if (timedOut || performance.now() - began > limitMs) return { ok: false, error: MSG.timeout };
    try { body = JSON.parse(text); } catch { return { ok: false, error: MSG.unreadable }; }
    return byStatus(res, body);
  } finally {
    clearTimeout(timer);
    if (signal) signal.removeEventListener('abort', stop);
  }
}

/* the health reply the app page accepts, frontend/web/src/lib/source.ts asHealth */
const healthy = d => isRecord(d) && (d.status === 'ok' || d.status === 'degraded') && isRecord(d.components)
  && ['llm', 'qdrant', 'postgres'].every(k => ['up', 'down'].includes(d.components[k]));
async function probe() {
  if (!ASKS_SERVER) return false;
  const r = await request('/health', { method: 'GET' }, HEALTH_LIMIT_MS);
  return r.ok && healthy(r.data);
}

/* a question is trimmed as the server trims it (Unicode white space; a BOM stays) and counted in code points, as it counts */
const WHITE = /[\t-\r \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/;
function trimmed(q) {
  let a = 0, b = q.length;
  while (a < b && WHITE.test(q[a])) a++;
  while (b > a && WHITE.test(q[b - 1])) b--;
  return q.slice(a, b);
}
const problem = q => q === '' ? MSG.empty : [...q].length > MAX_QUESTION_CHARS ? MSG.tooLong : '';

/* one conversation is one thread on the server, so a follow-up keeps its context; made when first needed */
let thread = '';
const newThread = () => Array.from(crypto.getRandomValues(new Uint8Array(THREAD_BYTES)), b => b.toString(16).padStart(2, '0')).join('');
/* a reply the card can draw: every field it reads, in the form it reads it */
const readable = x => isRecord(x) && typeof x.answer === 'string' && typeof x.outcome === 'string'
  && Array.isArray(x.citations) && x.citations.every(c => isRecord(c) && typeof c.text === 'string')
  && Array.isArray(x.route) && x.route.every(r => typeof r === 'string') && (x.chart === null || isRecord(x.chart))
  && Number.isFinite(x.latency_ms);
async function askLive(question, signal) {
  if (!thread) thread = newThread();
  const init = { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question, thread_id: thread }) };
  const r = await request('/ask', init, ASK_LIMIT_MS, signal);
  return !r.ok || readable(r.data) ? r : { ok: false, error: MSG.unreadable };
}

/* the agent's reply in the answer card */
const OUTCOME = { refused: 'refuse', not_found: 'missing', clarify: 'clarify' };
const ROUTE = { sql: 'db', anomaly: 'un', kg: 'kg', rag: 'filing' };
const own = (o, k) => Object.hasOwn(o, k) ? o[k] : '';
const paras = text => text.split(/\n+/).filter(p => p.trim()).map(p => `<p>${h(p)}</p>`).join('');
/* a citation is text; it is a link only when it is an https: address (a text that is no address throws, and is text) */
const isHttps = s => { try { return new URL(s).protocol === 'https:'; } catch { return false; } };
const cite = c => `<li>${isHttps(c.text) ? `<a href="${h(c.text)}" target="_blank" rel="noreferrer">${h(c.text)}</a>` : h(c.text)}</li>`;
const isBars = c => c.chart_type === 'bar' && typeof c.x_field === 'string' && Array.isArray(c.y_fields) && c.y_fields.length === 1
  && Array.isArray(c.data) && c.data.length > 0 && c.data.every(r => isRecord(r) && Number.isFinite(r[c.y_fields[0]]) && r[c.y_fields[0]] >= 0);
function liveChart(c) {
  if (!isBars(c)) return `<p class="act"><a class="btn quiet" href="${appPage('#agent')}">See the chart on the app page</a></p>`;
  const y = c.y_fields[0], max = Math.max(...c.data.map(r => r[y]));
  return `<div class="board mini fig"><p class="hd">${h(c.title)}</p><div class="bars grow">${c.data.map(r => row(h(r[c.x_field] ?? ''), seg(max ? r[y] / max : 0), int.format(r[y]))).join('')}</div></div>`;
}
const liveWord = x => (LABEL[own(OUTCOME, x.outcome)] || [])[1];
/* a turn the agent answered, or its one error line (which can be empty) */
const isLive = t => 'reply' in t || 'error' in t;
function liveCard(t) {
  if ('error' in t) return `<div class="ans error" role="alert">${beam}<div><p class="tag">${ic(LABEL.error[0])}${LABEL.error[1]}</p><div class="txt"><p>${h(t.error)}</p></div><p class="act"><button class="btn" type="button" data-again="${t.key}">${ic('again')}Try again</button></p></div></div>`;
  const x = t.reply, label = own(OUTCOME, x.outcome), word = liveWord(x);
  return `<div class="ans ${label || 'ok'}">${beam}<div>${word ? `<p class="tag">${ic(LABEL[label][0])}${word}</p>` : ''}<div class="txt">${paras(x.answer)}</div>
  ${x.chart ? liveChart(x.chart) : ''}
  ${x.citations.length ? `<div class="src"><h3>Sources shown</h3><ul class="cites">${x.citations.map(cite).join('')}</ul></div>` : ''}
  ${x.route.length ? `<div class="src"><h3>Looked in</h3>${x.route.map(r => `<span class="sc">${own(ROUTE, r) ? chipFace(ROUTE[r]) : h(r)}</span>`).join('')}</div>` : ''}
  <p class="took">Answered in ${(x.latency_ms / MS_PER_SECOND).toFixed(1)} s</p></div></div>`;
}
/* the status line after a live reply */
const liveSay = t => 'error' in t ? t.error : `${liveWord(t.reply) || 'Answer ready'}. ${t.reply.answer}`;

/* the label above every page names the server once it answers */
function showLive() {
  document.querySelectorAll('.preview, #sheet .foot').forEach(p => { if (p.querySelector('a')) p.firstChild.nodeValue = `Live: ${location.host} `; });
}
