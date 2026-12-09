/* formats */
const usd0 = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });
const usd2 = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const int = new Intl.NumberFormat('en-US');
const dShort = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const dLong = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const mLong = new Intl.DateTimeFormat('en-GB', { month: 'short', year: 'numeric', timeZone: 'UTC' });
const utc = s => new Date(s + 'T00:00:00Z');
const keep = t => t.replace(/ /g, ' ');
const day = s => keep(dShort.format(utc(s))), date = s => keep(dLong.format(utc(s))), month = s => keep(mLong.format(utc(s)));
const M = v => Math.abs(v) >= 1e6 ? '$' + (v / 1e6).toFixed(1) + 'M' : v >= 1e4 ? '$' + Math.round(v / 1e3) + 'K' : usd0.format(v);
const axisM = v => M(v).replace('.0', '');
const amt = v => v ? M(v) : 'none', num = n => n ? int.format(n) : 'none', cents = v => v ? usd2.format(v) : 'none';
const inv = n => int.format(n) + (n === 1 ? ' invoice' : ' invoices');
const pct = (a, b) => a / b < .005 ? 'Under 1%' : Math.round(a / b * 100) + '%';
const pct1 = (a, b) => (a / b * 100).toFixed(1) + '%';
/* shares of one whole: the fewest decimals, or the asked one, at which the rounded parts add up to 100 */
const shares = (parts, first = 0) => { const all = sum(parts), at = d => parts.map(v => (v / all * 100).toFixed(d)); return at([first, 0, 1, 2].find(d => near(sum(at(d).map(Number)), 100)) ?? 1).map(x => x + '%'); };
/* a rate needs SHARE_MIN invoices; below that the count is shown */
const SHARE_MIN = 30;
const rate = (a, b) => b >= SHARE_MIN ? pct(a, b) : b ? `${a} of ${b}` : 'none';
const ic = n => `<svg class="i" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const h = s => String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
const beam = `<svg class="beam" viewBox="0 0 56 56" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><path d="M28 24v22M18 47h20"/><g class="arm"><path d="M9 24h38"/><circle cx="9" cy="24" r="6" fill="currentColor" stroke="none"/><circle cx="47" cy="24" r="6" fill="currentColor" stroke="none"/></g></svg>`;

/* state lives in the URL: #/page/case?c=NKE&t=light; an invoice of another company shows all entities */
const read = () => { const [p, q] = location.hash.replace(/^#\/?/, '').split('?'); const s = new URLSearchParams(q || ''); const [page, sub] = p.split('/'), k = s.get('c'), r = byId(page === 'exceptions' ? sub : page === 'ask' ? s.get('a') : ''); return { page: PAGES.some(x => x[0] === page) ? page : 'overview', sub: sub || '', co: C[k] && !(r && r.ticker !== k) ? k : 'ALL', g: [s.get('g'), k].find(x => x && Object.hasOwn(GRAPHS, x)) || GRAPH_FIRST, t:s.get('t') === 'light' ? 'light' : 'dark', q: s.get('q'), a: s.get('a') }; };
let S = read();
const url = (page, o = {}) => { const s = new URLSearchParams(); const n = { ...S, ...o }; if (n.co !== 'ALL') s.set('c', n.co); if (page === 'graph') s.set('g', n.g); if (n.t === 'light') s.set('t', 'light'); if (o.q !== undefined) s.set('q', o.q); if (o.a) s.set('a', o.a); const q = s.toString(); return '#/' + page + (q ? '?' + q : ''); };

/* pieces */
const MADE_UP = 'Company names are real; all payables are made up.';
const madeUp = `<p class="madeup">${ic('flask')}${MADE_UP}</p>`;
const row = (lb, parts, vl, sub, cls = '', tip = '') => `<div class="row ${cls}" ${tip ? `data-tip="${h(tip)}"` : ''}><span class="lb">${lb}</span><span class="tr" aria-hidden="true">${parts}</span><span class="vl">${vl}${sub ? ` <span>${sub}</span>` : ''}</span></div>`;
const seg = (v, cls = '') => v > 0 ? `<i class="${cls}" style="--v:${v.toFixed(5)}"></i>` : '';
/* a table that becomes one block per row on a small screen; roles keep it a table there */
const grid = (cap, head, rows, cls = '') => `<table class="${cls}" role="table"><caption class="vh">${cap}</caption><thead role="rowgroup"><tr role="row">${head.map(x => `<th scope="col" role="columnheader">${x}</th>`).join('')}</tr></thead><tbody role="rowgroup">${rows.map(r => `<tr role="row">${r.map((c, i) => i ? `<td role="cell" data-h="${h(String(head[i]).replace(/<[^>]*>/g, ''))}">${c}</td>` : `<th scope="row" role="rowheader">${c}</th>`).join('')}</tr>`).join('')}</tbody></table>`;
const nums = (cap, head, rows, label = 'Show the numbers') => `<details class="nums"><summary>${label}</summary>${grid(cap, head, rows)}</details>`;
const nextBox = items => `<section class="next" aria-labelledby="nx"><h2 id="nx">Do this next</h2><ol>${items.map(([t, l, u]) => `<li><p>${t}</p><a href="${u}" ${/^#[a-z]/.test(u) ? `data-jump="${u.slice(1)}"` : ''}>${l}</a></li>`).join('')}</ol></section>`;
const notes = items => `<section class="notes" aria-labelledby="nt"><h2 id="nt">Notes to the figures</h2><ol>${[...items, ['Company names are real', 'the vendors, invoices and payments are made up for this demo. Amounts are US dollars, as of 31 Dec 2023.']].map(([t, x]) => `<li><p><b>${t}</b>: ${x}</p></li>`).join('')}</ol></section>`;
const NOTE = {
  owed: ['Owed', 'every invoice dated on or before 31 Dec 2023 and not paid by then.'],
  due: ['Due in N days', 'counts N days with 31 Dec included: 7 days run to 6 Jan, 30 days to 29 Jan. Day 30 falls inside the week of 28 Jan, so whole weeks do not add up to it.'],
  late: ['Past due', `the due date is before 31 Dec 2023. ${MEAS.dueOnTheDay[0]} group invoices (${M(MEAS.dueOnTheDay[1])}) due on that very day are not past due; they count in the first week.`],
  run: ['In all by then', 'what is past due plus every week up to that one. The last week equals what is owed.'],
  first: ['First months', 'the data starts on 1 Jan 2022 with nothing owed, so Jan to Apr 2022 fill up and are drawn grey.'],
  all: ['All entities', `${companies.length} unrelated companies added up for this demo, not a real group.`],
  selected: ['Selected for review', 'someone should look at the invoice. It is not a finding against anyone.'],
  onTime: ['On time', 'paid on or before the due date, counted over invoices due before 31 Dec 2023. An unpaid one counts as late. December 2023 is not complete: invoices due on 31 Dec are left out.'],
  serious: ['More than 15 days late', 'counted over invoices that fell due more than 15 days ago.'],
  shares: ['Shares', `a share needs at least ${SHARE_MIN} invoices; below that the counts are shown.`],
  reason: ['Reasons', 'an invoice can have more than one. Amounts by reason use the first one in this order: duplicate, new vendor, split, spike, weekend.'],
};
const company = r => S.co === 'ALL' ? r.co : '';

/* cash out by week: radios, so arrow keys and focus come with the platform */
const span = w => `${day(w.from)} to ${day(w.to)}`;
const peakOf = c => c.wa.indexOf(Math.max(...c.wa));
function strip(c) {
  const max = Math.max(c.late[1], ...c.wa), peak = peakOf(c);
  const cell = (i, v, lb, n, cls, name, upto) => `<label class="wk ${cls} ${v ? '' : 'zero'}" style="--v:${(v / max).toFixed(4)};--k:${i}"><input type="radio" name="wk" value="${i}" ${i === 1 ? 'checked' : ''} aria-label="${name}: ${amt(v)}${n ? `, ${inv(n)}` : ''}${upto ? `, ${M(upto)} in all by then, past due included` : ''}"><span class="plot" aria-hidden="true"><span class="fill"></span><span class="amt">${amt(v)}</span></span><span class="dt" aria-hidden="true">${lb}</span></label>`;
  return `<fieldset class="strip"><legend class="vh">Cash out by week: choose a week</legend>
  <h2>${peak ? `The heaviest week starts ${day(c.weeks[peak].from)}` : 'This week is the heaviest'}: ${M(c.wa[peak])} on ${inv(c.wc[peak])}</h2><p class="read" id="read"></p>
  <div class="weeks rise">${cell(0, c.late[1], 'Past due', c.late[0], 'due show', 'Past due')}${c.wa.map((v, k) => cell(k + 1, v, k ? day(c.weeks[k].from) : 'This week', c.wc[k], k === peak ? 'show' : '', 'Week of ' + day(c.weeks[k].from), c.late[1] + sum(c.wa.slice(0, k + 1)))).join('')}</div></fieldset>`;
}
function readout(c, i) {
  const el = document.getElementById('read'); if (!el) return;
  if (i === 0) { el.innerHTML = `<b>${M(c.late[1])}</b><span>past due on ${inv(c.late[0])}</span>`; return; }
  const k = i - 1, upto = c.late[1] + sum(c.wa.slice(0, i));
  el.innerHTML = `<b>${c.wa[k] ? M(c.wa[k]) : 'Nothing due'}</b><span>${k === 0 ? 'this week' : 'week ' + i} (${span(c.weeks[k])})${c.wc[k] ? `, ${inv(c.wc[k])}` : ''}${k ? `; ${M(upto)} in all by then, past due included` : ''}</span>`;
}
const bridge = c => {
  const last = c.months.at(-1), o = last.opening_amount, i = last.invoiced_amount, p = last.paid_amount, top = o + i, f = v => (v / top).toFixed(4);
  const bar = (cls, b, v, l, text, lb) => `<li class="${cls}"><span class="plot" style="--l:${l}"><span class="fill" style="--b:${b};--v:${v}"></span><span class="amt" style="--b:${b};--v:${v}">${text}</span></span><span class="lb">${lb}</span></li>`;
  return `<ul class="bridge">${bar('end', 0, f(o), f(o), M(o), 'Owed on 30&nbsp;Nov')}${bar('up', f(o), f(i), 1, '+' + M(i), 'Invoiced in Dec')}${bar('down', f(top - p), f(p), f(c.open[1]), '−' + M(p), 'Paid in Dec')}${bar('end', 0, f(c.open[1]), 0, M(c.open[1]), 'Owed on 31&nbsp;Dec')}</ul>`;
};

/* one value per month, as a line or as columns. A range input carries keyboard and screen reader; the pointer moves it too. */
const charts = {};
const niceStep = max => { const p = 10 ** Math.floor(Math.log10(max / 3)); return [1, 2, 2.5, 5, 10].map(k => k * p).find(s => max / s <= 4); };
function months24(id, { pts, fmt, axis = fmt, name, max, bars, step }) {
  const vals = pts.map(p => p.v).filter(v => v !== null), st = step || niceStep(Math.max(...vals)), top = max || Math.ceil(Math.max(...vals) / st) * st, n = pts.length;
  const x = i => ((i + .5) / n * 100).toFixed(3), y = v => (100 - v / top * 100).toFixed(3);
  charts[id] = { pts, fmt, x };
  const ticks = Array.from({ length: Math.round(top / st) + 1 }, (_, k) => k * st);
  const runs = []; pts.forEach((p, i) => { const q = pts[i + 1]; if (p.v !== null && q && q.v !== null) runs.push(`<path class="${p.mute || q.partial ? 'm' : ''}" d="M${x(i)} ${y(p.v)}L${x(i + 1)} ${y(q.v)}"/>`); });
  const solid = pts.map((p, i) => [p, i]).filter(([p]) => p.v !== null);
  const area = `<path class="area" d="M${x(solid[0][1])} 100${solid.map(([p, i]) => `L${x(i)} ${y(p.v)}`).join('')}L${x(solid.at(-1)[1])} 100Z"/>`;
  const end = pts.at(-1), lab = pts.map((p, i) => [p, i]).filter(([p, i]) => i === 0 || i === n - 1 || ((p.m.slice(5) === '01' || (p.m.slice(5) === '07' && i > 4)) && n - i > 3));
  return `<div class="lc ${bars ? 'cols' : ''}" data-lc="${id}"><p class="lc-read" aria-hidden="true"></p><div class="lc-plot">
  ${ticks.map(t => `<span class="yt" style="--y:${(t / top).toFixed(4)}"><span>${axis(t)}</span></span>`).join('')}
  <div class="lc-in">${bars ? pts.map((p, i) => `<i class="col ${p.start ? 's' : p.mute ? 'm' : ''}" style="--x:${x(i)};--v:${(p.v / top).toFixed(4)};--n:${n}"></i>`).join('') : `<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${area}${runs.join('')}</svg><i class="dot ${end.partial ? 'open' : ''}" style="--x:${x(n - 1)};--v:${(end.v / top).toFixed(4)}"></i>`}<i class="cross"></i>
  <input type="range" min="0" max="${n - 1}" value="${n - 1}" step="1" aria-label="${name}: choose a month"></div>
  ${lab.map(([p, i]) => `<span class="xt ${i === n - 1 ? 'last' : p.m.slice(5) === '07' ? 'mid' : ''}" style="--x:${x(i)}">${month(p.m + '-01')}</span>`).join('')}</div></div>`;
}
function setMonth(el, i) {
  const c = charts[el.dataset.lc], p = c.pts[i], inp = el.querySelector('input'), text = p.v === null ? 'too few invoices' : c.fmt(p.v);
  inp.value = i; inp.setAttribute('aria-valuetext', `${p.name}: ${text}${p.note ? ', ' + p.note : ''}`);
  el.querySelector('.lc-read').innerHTML = `<b>${text}</b><span>${p.name}${p.note ? `, ${p.note}` : ''}</span>`;
  const cross = el.querySelector('.cross'); cross.style.setProperty('--x', c.x(i)); el.querySelectorAll('.col').forEach((b, k) => b.classList.toggle('on', k === i));
}
