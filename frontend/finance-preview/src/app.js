/* frame and events */
const main = document.getElementById('main'), co = document.getElementById('co');
/* the dashboards pick among the group and five companies; the graph page among every company in the graph */
const PICK = {
  pages: Object.entries(C).map(([k, c]) => `<option value="${k}">${c.name}</option>`).join(''),
  graph: Object.values(GRAPHS).map(g => [g.ticker, short(g.company_name)]).sort((a, b) => a[1].localeCompare(b[1]))
    .map(([k, n]) => `<option value="${k}">${h(n)}</option>`).join(''),
};
let picking = '';
const calm = () => matchMedia('(prefers-reduced-motion:reduce)').matches;
const jumpTo = id => { const el = document.getElementById(id); el.scrollIntoView({ behavior: calm() ? 'auto' : 'smooth' }); el.focus({ preventScroll: true }); };
const here = () => S.page + (S.sub ? '/' + S.sub : '');
function paint() {
  const c = C[S.co], r = S.page === 'exceptions' && S.sub ? byId(S.sub) : null, name = r ? `Invoice ${r.invoice_number}` : S.sub && S.page === 'exceptions' ? 'Case not found' : PAGES.find(p => p[0] === S.page)[1];
  document.documentElement.dataset.theme = S.t;
  document.querySelector('meta[name=theme-color]').content = S.t === 'light' ? '#F2F4FA' : '#0B1122';
  document.title = name + ' | SovereignFin';
  document.getElementById('where').textContent = r ? 'Invoice' : name;
  document.querySelectorAll('.nav').forEach(n => { n.innerHTML = PAGES.map(([p, l]) => `<a href="${url(p)}" ${p === S.page ? 'aria-current="page"' : ''}>${ic(p)}${l}${p === 'exceptions' && c.unp[0] ? `<span class="n">${c.unp[0]}<span class="vh"> to check</span></span>` : ''}</a>`).join(''); });
  document.querySelectorAll('a.word').forEach(a => { a.href = url('overview'); });
  const list = S.page === 'graph' ? 'graph' : 'pages';
  if (list !== picking) { co.innerHTML = PICK[list]; picking = list; }
  co.value = list === 'graph' ? S.g : S.co;
  const th = document.getElementById('theme'); th.setAttribute('aria-label', S.t === 'dark' ? 'Use the light theme' : 'Use the dark theme'); th.innerHTML = ic(S.t === 'dark' ? 'sun' : 'moon');
  main.className = S.page === 'ask' ? 'ask' : 'page';
  /* a question being typed outlives a redraw */
  const box = document.getElementById('qq'), draft = box ? box.value : '';
  /* a date stays on one line */
  main.innerHTML = V[S.page](c).replace(/(\d) (?=(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\b)/g, '$1 ').replace(/\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec) (?=\d{4}\b)/g, '$1 ');
  turns.forEach(t => { const el = document.querySelector(`#t${t.key} .q`); if (el) el.textContent = t.q; });
  if (draft && S.page === 'ask') document.getElementById('qq').value = draft;
  readout(c, 1);
  document.querySelectorAll('[data-lc]').forEach(el => setMonth(el, charts[el.dataset.lc].pts.length - 1));
}
let turnKey = 0;
const pending = new Map();
const turnOf = () => S.page === 'ask' && qa(S.q) ? [{ key: ++turnKey, id: S.q, q: qa(S.q).q, co: S.co }] : [];
/* a new conversation: questions still out are dropped, and the next one starts a new thread on the server */
function restart(list) { pending.forEach(c => c.abort()); pending.clear(); thread = ''; turns = list; }
function go() {
  const before = S; S = read(); const moved = before.page !== S.page || before.sub !== S.sub;
  if (S.page === 'ask' && (before.page !== 'ask' || before.q !== S.q)) restart(turnOf());
  const done = () => { paint(); if (moved) { scrollTo(0, 0); main.focus({ preventScroll: true }); } };
  /* a second quick move skips the first transition; that is no error */
  if (moved && document.startViewTransition && !calm()) document.startViewTransition(done).ready.catch(e => { if (e.name !== 'AbortError') throw e; });
  else done();
}
addEventListener('hashchange', () => { if (/^#\//.test(location.hash) || !location.hash) go(); });
document.getElementById('skip').addEventListener('click', e => { e.preventDefault(); main.focus(); });
co.addEventListener('change', () => { location.hash = url(S.page, S.page === 'graph' ? { g: co.value } : { co: co.value }); });
document.getElementById('theme').addEventListener('click', () => { const keep = S.page === 'ask' ? { ...(S.q ? { q: S.q } : {}), ...(S.a ? { a: S.a } : {}) } : {}; location.hash = url(here(), { ...keep, t: S.t === 'dark' ? 'light' : 'dark' }); });
const sheet = document.getElementById('sheet');
document.getElementById('open').addEventListener('click', () => sheet.showModal());
document.getElementById('shut').addEventListener('click', () => sheet.close());
sheet.addEventListener('click', e => { if (e.target === sheet || e.target.closest('a')) sheet.close(); });
main.addEventListener('change', e => { if (e.target.name === 'wk') readout(C[S.co], +e.target.value); });
main.addEventListener('input', e => { const lc = e.target.closest('[data-lc]'); if (lc) setMonth(lc, +e.target.value); });

/* chat */
const ANSWER_DELAY_MS = 900;
const say = text => { document.getElementById('say').textContent = text; };
const focusBox = () => document.getElementById('qq').focus({ preventScroll: true });
/* the answer lands in its own turn, if the conversation still has it; only that card is drawn again */
function settle(key, patch) {
  if (!turns.some(t => t.key === key)) return;
  turns = turns.map(t => t.key === key ? { ...t, ...patch, busy: false } : t);
  const t = turns.find(x => x.key === key), card = document.querySelector(`#t${key} .ans`);
  if (!card) return;
  card.outerHTML = answer(t); focusBox();
  const x = !isLive(t) && qa(t.id) && qa(t.id).make(C[t.co]);
  say(isLive(t) ? liveSay(t) : x ? (x.label ? LABEL[x.label][1] : 'Answer ready') + '. ' + x.a.join(' ').replace(/&amp;/g, '&') : FREE);
}
async function sendLive(t) {
  const stop = new AbortController(); pending.set(t.key, stop);
  const r = await askLive(t.q, stop.signal);
  if (stop.signal.aborted) return;
  pending.delete(t.key);
  settle(t.key, r.ok ? { reply: r.data } : { error: r.error });
}
function send(q, id, company) {
  const t = { key: ++turnKey, q, id, co: company || S.co, busy: true }; turns = [...turns, t]; paint();
  document.getElementById('t' + t.key).scrollIntoView({ behavior: calm() ? 'auto' : 'smooth' }); focusBox();
  ready.then(hasServer => { if (hasServer) return sendLive(t); setTimeout(() => settle(t.key, {}), calm() ? 0 : ANSWER_DELAY_MS); });
}
/* the page is drawn again after the address changes, so the focus follows that */
function freshAsk() { addEventListener('hashchange', focusBox, { once: true }); location.hash = url('ask'); }
main.addEventListener('click', e => {
  let el; const on = s => (el = e.target.closest(s));
  if (on('[data-jump]')) { e.preventDefault(); jumpTo(el.dataset.jump); }
  else if (on('[data-q]')) send(qa(el.dataset.q).q, el.dataset.q);
  else if (on('[data-pick]')) send(`Who are ${C[el.dataset.pick].name}’s largest vendors?`, 'its', el.dataset.pick);
  else if (on('[data-retry]')) { turns = turns.slice(0, -1); send(qa(el.dataset.retry).q, el.dataset.retry); }
  else if (on('[data-again]')) { const t = turns.find(x => x.key === +el.dataset.again); if (t) { turns = turns.filter(x => x !== t); send(t.q, t.id, t.co); } }
  else if (on('[data-new]')) { restart([]); if (S.q || S.a) freshAsk(); else { paint(); focusBox(); } }
  else if (on('[data-drop]')) freshAsk();
  else if (on('[data-csv]')) csv();
});
/* live: any question goes to the agent, after the checks the server makes too; recorded: a known question gets its answer.
   The question is the text in the box when it is sent, also while the health check runs; sending that same text again
   meanwhile sends it once, and text typed meanwhile stays in the box */
let waiting = null;
main.addEventListener('submit', async e => {
  e.preventDefault();
  const typed = document.getElementById('qq')?.value;
  if (typed === undefined || typed === waiting) return;
  waiting = typed;
  /* the page may be drawn again meanwhile, so the box is looked up once more */
  const hasServer = await ready, box = document.getElementById('qq');
  waiting = null;
  if (!box) return;
  const t = hasServer ? trimmed(typed) : typed.trim(), bad = hasServer && problem(t);
  if (bad) { document.getElementById('qerr').textContent = bad; return; }
  if (!t) return;
  const plain = s => s.toLowerCase().replace(/’/g, "'"), x = !hasServer && QA.find(k => k.id !== 'error' && plain(k.q) === plain(t));
  if (box.value === typed) box.value = '';
  send(t, x ? x.id : undefined);
});
main.addEventListener('keydown', e => { if (e.target.id === 'qq' && e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); e.target.form.requestSubmit(); } });

/* the list on screen as a file; a cell that a spreadsheet could read as a formula gets a leading apostrophe */
const cell = v => { const s = String(v), t = typeof v === 'string' && /^[=+\-@\t\r]/.test(s) ? "'" + s : s; return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
const csvText = c => [['Company', 'Vendor', 'Invoice', 'Invoice date', 'Due date', 'Days late', 'Amount USD', 'Data'], ...lateHead(c).map(r => [r.company_name, r.vendor_name, r.invoice_number, r.invoice_date, r.due_date, r.days_late, r.amount, R.meta.label])].map(r => r.map(cell).join(',')).join('\r\n');
function csv() {
  const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(new Blob(['﻿' + csvText(C[S.co])], { type: 'text/csv' })), download: 'past-due-2023-12-31.csv' });
  a.click(); URL.revokeObjectURL(a.href); say('The list was saved as a file.');
}

/* pointer: the month under it, or the exact figure of a bar; the same figures are in the tables */
const tip = document.getElementById('tip');
function monthAt(e) {
  const p = e.target.closest('.lc-in'); if (!p) return;
  const r = p.getBoundingClientRect(), lc = p.closest('[data-lc]'), n = charts[lc.dataset.lc].pts.length;
  setMonth(lc, Math.max(0, Math.min(n - 1, Math.floor((e.clientX - r.left) / r.width * n))));
}
main.addEventListener('pointerdown', monthAt);
main.addEventListener('pointermove', e => {
  monthAt(e);
  const t = e.target.closest('[data-tip]'); if (!t || e.pointerType === 'touch') { tip.hidden = true; return; }
  const [a, b] = t.dataset.tip.split('|'); tip.replaceChildren(Object.assign(document.createElement('b'), { textContent: a }), b || ''); tip.hidden = false;
  tip.style.left = Math.max(8, Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 10)) + 'px'; tip.style.top = Math.min(e.clientY + 16, innerHeight - tip.offsetHeight - 8) + 'px';
});
main.addEventListener('pointerleave', () => { tip.hidden = true; });
addEventListener('keydown', e => { if (e.key === 'Escape') tip.hidden = true; });
addEventListener('scroll', () => { tip.hidden = true; }, { passive: true });
turns = turnOf();
paint();
/* the health check decides the mode once; the graph page waits for it to pick the frame's address */
const ready = probe().then(hasServer => { live = hasServer; if (hasServer) showLive(); if (S.page === 'graph' || (hasServer && S.page === 'ask')) paint(); return hasServer; });
