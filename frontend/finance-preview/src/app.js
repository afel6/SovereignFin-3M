/* frame and events */
const main = document.getElementById('main'), co = document.getElementById('co');
co.innerHTML = Object.entries(C).map(([k, c]) => `<option value="${k}">${c.name}</option>`).join('');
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
  co.value = S.co;
  const th = document.getElementById('theme'); th.setAttribute('aria-label', S.t === 'dark' ? 'Use the light theme' : 'Use the dark theme'); th.innerHTML = ic(S.t === 'dark' ? 'sun' : 'moon');
  main.className = S.page === 'ask' ? 'ask' : 'page';
  /* a date stays on one line */
  main.innerHTML = V[S.page](c).replace(/(\d) (?=(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\b)/g, '$1 ').replace(/\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec) (?=\d{4}\b)/g, '$1 ');
  turns.forEach((t, n) => { const el = document.querySelector(`#t${n} .q`); if (el) el.textContent = t.q; });
  readout(c, 1);
  document.querySelectorAll('[data-lc]').forEach(el => setMonth(el, charts[el.dataset.lc].pts.length - 1));
}
const turnOf = () => S.page === 'ask' && qa(S.q) ? [{ id: S.q, q: qa(S.q).q, co: S.co }] : [];
function go() {
  const before = S; S = read(); const moved = before.page !== S.page || before.sub !== S.sub;
  if (S.page === 'ask' && (before.page !== 'ask' || before.q !== S.q)) turns = turnOf();
  const done = () => { paint(); if (moved) { scrollTo(0, 0); main.focus({ preventScroll: true }); } };
  if (moved && document.startViewTransition && !calm()) document.startViewTransition(done); else done();
}
addEventListener('hashchange', () => { if (/^#\//.test(location.hash) || !location.hash) go(); });
document.getElementById('skip').addEventListener('click', e => { e.preventDefault(); main.focus(); });
co.addEventListener('change', () => { location.hash = url(S.page, { co: co.value }); });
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
function send(q, id, company) {
  const n = turns.length; turns = [...turns, { q, id, co: company || S.co, busy: true }]; paint();
  document.getElementById('t' + n).scrollIntoView({ behavior: calm() ? 'auto' : 'smooth' }); focusBox();
  setTimeout(() => {
    turns = turns.map((t, k) => k === n ? { ...t, busy: false } : t); if (S.page !== 'ask' || !turns[n]) return;
    paint(); focusBox();
    const x = qa(id) && qa(id).make(C[turns[n].co]);
    say(x ? (x.label ? LABEL[x.label][1] : 'Answer ready') + '. ' + x.a.join(' ').replace(/&amp;/g, '&') : 'This mock answers a fixed set of questions.');
  }, calm() ? 0 : ANSWER_DELAY_MS);
}
/* the page is drawn again after the address changes, so the focus follows that */
function freshAsk() { addEventListener('hashchange', focusBox, { once: true }); location.hash = url('ask'); }
main.addEventListener('click', e => {
  let el; const on = s => (el = e.target.closest(s));
  if (on('[data-jump]')) { e.preventDefault(); jumpTo(el.dataset.jump); }
  else if (on('[data-q]')) send(qa(el.dataset.q).q, el.dataset.q);
  else if (on('[data-pick]')) send(`Who are ${C[el.dataset.pick].name}’s largest vendors?`, 'its', el.dataset.pick);
  else if (on('[data-retry]')) { turns = turns.slice(0, -1); send(qa(el.dataset.retry).q, el.dataset.retry); }
  else if (on('[data-new]')) { turns = []; if (S.q || S.a) freshAsk(); else { paint(); focusBox(); } }
  else if (on('[data-drop]')) freshAsk();
  else if (on('[data-csv]')) csv();
});
main.addEventListener('submit', e => { e.preventDefault(); const t = document.getElementById('qq').value.trim(); if (!t) return; const plain = s => s.toLowerCase().replace(/’/g, "'"), x = QA.find(k => k.id !== 'error' && plain(k.q) === plain(t)); send(t, x && x.id); });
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
