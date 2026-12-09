/* pages: Exceptions, a case, Knowledge graph */
const kindName = k => KIND[k].name;
const reasonTags = r => [r.first_kind, ...r.reason_kinds.filter(k => k !== r.first_kind)].map(kindName).join(', then ').replace(/, then (.)/g, (m, x) => ', ' + x.toLowerCase());
const when = r => r.is_unpaid ? `Due ${date(r.due_date)}` : `Paid ${date(r.paid_on)}`;
const LANES = [[1, 'hold', 'Hold and compare first'], [2, 'amount', 'Then confirm the amount'], [3, 'paid', 'Already paid, look back']];

function reasonBoard(c) {
  const r = unpaidByReason(c), [k, [n, v]] = r[0], max = v || 1;
  const title = !c.unp[0] ? 'Nothing selected for review is waiting for payment' : near(v, c.unp[1]) ? (n === 1 ? `The one unpaid invoice ${k === 'duplicate_invoice' ? 'looks like a duplicate' : `is ${k === 'amount_spike' ? 'an amount spike' : 'a split payment'}`}` : `All ${M(v)} is on ${KIND[k].plural}`) : `${KIND[k].plural[0].toUpperCase() + KIND[k].plural.slice(1)} hold ${M(v)} of the ${M(c.unp[1])}`;
  return `<div><h2>${title}</h2><p class="note">Not paid yet, by first reason, US dollars</p><div class="bars grow">${r.map(([kk, [a, b]]) => row(kindName(kk), seg(b / max), amt(b), a ? inv(a) : '', a ? '' : 'none', a ? `${usd2.format(b)}|${kindName(kk)}, ${inv(a)}` : '')).join('')}</div>${c.key === 'ALL' ? `<p class="note">${MEAS.kinds.amount_spike[2] - (c.unp[0] - c.high[0])} split payments are amount spikes too; they count once, as splits.</p>` : ''}</div>
  ${nums('Not paid yet, by first reason', ['Reason', 'Invoices', 'Amount'], r.map(([kk, [a, b]]) => [kindName(kk), a || 'none', b ? usd2.format(b) : 'none']))}`;
}
function selectedPanel(c) {
  const paid = [c.rev[0] - c.unp[0], c.rev[1] - c.unp[1]];
  if (c.key !== 'ALL') {
    const max = Math.max(paid[0], c.unp[0]);
    return `<section class="panel"><h2>${c.unp[0] ? `${int.format(paid[0])} of the ${inv(c.rev[0])} selected for ${c.say} are already paid` : `All ${inv(c.rev[0])} selected for ${c.say} are already paid`}</h2><p class="sub">Selected for review since 1 Jan 2022, number of invoices</p><div class="bars grow">${row('Not paid yet', seg(c.unp[0] / max, 'w'), c.unp[0] || 'none', c.unp[0] ? M(c.unp[1]) : '', c.unp[0] ? '' : 'dim')}${row('Already paid', seg(paid[0] / max, 'm'), int.format(paid[0]), M(paid[1]))}</div><p class="sub gap">Reasons are counted above for the unpaid ones. For the paid ones this mock holds reasons for all entities only. <a href="${url('exceptions', { co: 'ALL' })}">See all entities</a></p></section>`;
  }
  const ks = Object.entries(MEAS.kinds).sort((a, b) => b[1][0] - a[1][0]), max = ks[0][1][0];
  return `<section class="panel"><h2>Weekend payments are the most common reason, and all are already paid</h2><p class="sub">Invoices selected since 1 Jan 2022, by reason; one invoice can have more than one</p><div class="bars grow">${ks.map(([k, [n, v, u]]) => row(kindName(k), seg(u / max, 'w') + seg((n - u) / max, 'm'), int.format(n), u ? `${u} unpaid` : 'all paid', '', `${int.format(n)} selected|${kindName(k)}: ${usd2.format(v)}, ${u || 'none'} unpaid`)).join('')}</div><p class="key"><span><i class="w"></i>Not paid yet</span><span><i class="m"></i>Already paid</span></p>${nums('Selected by reason', ['Reason', 'Selected', 'Unpaid', 'Amount'], ks.map(([k, [n, v, u]]) => [kindName(k), int.format(n), u || 'none', usd2.format(v)]))}</section>`;
}
function unpaidByCompany(c) {
  const all = c.key === 'ALL', list = companies.filter(x => x.to_review_unpaid_count).sort((a, b) => b.to_review_unpaid_amount - a.to_review_unpaid_amount), top3 = sum(list.slice(0, 3).map(x => x.to_review_unpaid_amount)), own = list.find(x => x.ticker === c.key);
  const show = own && list.indexOf(own) > 7 ? [...list.slice(0, 7), own] : list.slice(0, 8), max = list[0].to_review_unpaid_amount;
  const title = all ? `${list.slice(0, 3).map(x => h(x.name)).join(', ').replace(/, ([^,]*)$/, ' and $1')} hold ${pct(top3, C.ALL.unp[1])} of it` : own ? `${c.say} ranks ${list.indexOf(own) + 1} of the ${list.length} companies with something to check` : `${c.say} has nothing to check; ${list.length} of ${companies.length} companies do`;
  return `<section class="panel"><h2>${title}</h2><p class="sub">Not paid yet and selected for review, by company; ${show.includes(own) && list.indexOf(own) > 7 ? `the first 7 and ${c.say}` : 'the first 8'} of ${list.length} that have any, US dollars</p><div class="bars wide grow">${show.map(x => { const dim = !all && own && x !== own; return row(h(x.name), seg(x.to_review_unpaid_amount / max, dim ? 'm' : ''), M(x.to_review_unpaid_amount), inv(x.to_review_unpaid_count), dim ? 'dim' : '', `${usd2.format(x.to_review_unpaid_amount)}|${x.company_name}, ${inv(x.to_review_unpaid_count)}`); }).join('')}</div>${nums('Not paid yet and selected for review, by company', ['Company', 'Invoices', 'Amount'], list.map(x => [h(x.company_name), x.to_review_unpaid_count, usd2.format(x.to_review_unpaid_amount)]), `Show all ${list.length} companies`)}</section>`;
}
function lane(c, [n, icn, title], [cnt, v], cap) {
  const rows = poolOf(c.key, n), cards = n === 3 ? [...rows.filter(r => !r.near), ...rows.filter(r => r.near)] : rows.slice(0, 6), rest = cnt - cards.length, held = rows.length - cards.length;
  const note = !cnt ? '' : !cards.length ? `${inv(cnt)}, not in this mock.` : rest > 0 ? `${int.format(rest)} more, ${held ? `${int.format(held)} in the table below and ${int.format(rest - held)} ` : ''}not in this mock.` : '';
  return `<section class="lane l${n}" aria-label="${title}"><span class="node" aria-hidden="true">${n}</span><header><h3>${title}${ic(icn)}</h3><p class="big">${amt(v)}</p><p class="cnt">${cnt ? inv(cnt) + cap : 'No invoice here'}</p></header><div class="cards">${cards.map(r => `<a class="card" href="${url('exceptions/' + r.id)}"><span class="v">${usd0.format(r.amount)}</span><span class="k">${h(r.vendor_name)}</span>${S.co === 'ALL' ? `<span class="s">${h(r.co)}</span>` : ''}<span class="s r"><span>${kindName(r.first_kind)}</span><span>${when(r)}</span></span></a>`).join('')}${note ? `<p class="more">${note}</p>` : ''}</div></section>`;
}
function queue(c) {
  const rows = poolOf(c.key).filter(r => r.is_unpaid); if (!rows.length) return '';
  const all = c.key === 'ALL';
  return nums('Not paid yet, in review order', [...(all ? ['Company'] : []), 'Vendor', 'Reason', 'Due', 'Amount'], rows.map(r => [...(all ? [h(r.co)] : []), `<a href="${url('exceptions/' + r.id)}">${h(r.vendor_name)}</a>`, kindName(r.first_kind), date(r.due_date), usd2.format(r.amount)]), `Show the ${rows.length} unpaid ${rows.length === 1 ? 'row' : 'rows'} of this mock in review order`).replace('class="nums"', 'class="nums list"');
}

const holdHow = c => {
  const r = Object.fromEntries(unpaidByReason(c)), [d] = r.duplicate_invoice, [s] = r.split_payment;
  return [d && (d === 1 ? (s ? 'compare the look-alike' : 'compare it with its look-alike') : `compare the ${d} look-alikes`), s && (s === 1 ? 'add up the split' : `add up the ${s} splits`)].filter(Boolean).join(' and ');
};

V.exceptions = c => {
  if (S.sub) return V.case(c);
  const all = S.co === 'ALL', paid = [c.rev[0] - c.unp[0], c.rev[1] - c.unp[1]], l2 = [c.unp[0] - c.high[0], c.unp[0] - c.high[0] ? c.unp[1] - c.high[1] : 0], first = poolOf(c.key, 1)[0], spike = poolOf(c.key, 2)[0];
  return `${lead(c.unp[0] ? `${inv(c.unp[0])} selected for review ${c.unp[0] === 1 ? 'is' : 'are'} not paid yet: ${M(c.unp[1])} can still be held.` : `No unpaid ${c.say} invoice is selected for review.`, jump('lanes', 'Go to the list'), `${inv(c.rev[0])} (${M(c.rev[1])}) were selected in total; ${c.unp[0] ? `${int.format(paid[0])} of them` : 'all'} are already paid. Selected for review means someone should look, nothing more.`)}
  <section class="board" aria-label="Not paid yet and selected for review">
    <div><h2>Can still be held</h2><p class="hero">${c.unp[1] ? M(c.unp[1]) : 'none'}</p><p class="trend">${c.unp[1] ? c.rev[0] >= SHARE_MIN ? `${pct(c.unp[1], c.rev[1])} of the ${M(c.rev[1])} selected for review` : `of the ${M(c.rev[1])} selected for review, ${c.unp[0]} of ${c.rev[0]} invoices` : `Everything selected (${M(c.rev[1])}) is already paid`}</p>
    <div class="meter" role="img" aria-label="${amt(c.unp[1])} unpaid of ${M(c.rev[1])} selected">${c.unp[1] ? `<i style="--v:${(c.unp[1] / c.rev[1]).toFixed(4)}"></i>` : ''}</div><dl class="facts">${fact('Duplicates and splits', amt(c.high[1]), c.high[0] ? inv(c.high[0]) : 'no invoice')}${fact('Amount spikes', amt(l2[1]), l2[0] ? inv(l2[0]) : 'no invoice')}${fact('Already paid', M(paid[1]), inv(paid[0]))}</dl></div>
    ${reasonBoard(c)}
  </section>
  <div class="two">${selectedPanel(c)}${unpaidByCompany(c)}</div>
  <section aria-labelledby="ln"><h2 id="ln" class="vh">Invoices by priority</h2><div class="lanes" id="lanes" tabindex="-1">
    ${lane(c, LANES[0], c.high, ', duplicates and splits')}${lane(c, LANES[1], l2, ', amount spikes')}${lane(c, LANES[2], paid, '')}</div>${queue(c)}</section>
  ${nextBox([
    c.high[0] ? [`Hold ${inv(c.high[0])} (${M(c.high[1])}): ${holdHow(c)}.`, `Open ${all ? 'the largest' : 'the first'}`, url('exceptions/' + (first || POOL[0]).id)] : ['No duplicate or split is waiting for payment here.', 'See all entities', url('exceptions', { co: 'ALL' })],
    l2[0] ? [`Confirm ${inv(l2[0])} (${M(l2[1])}) with the vendor before the next payment run.`, ...(spike ? ['Open the largest', url('exceptions/' + spike.id)] : ['See what falls due', url('cash')])] : ['No unpaid amount spike here.', 'See what falls due', url('cash')],
    ['Ask why a set of invoices was selected, with the sources.', 'Ask about Peloton’s split payments', url('ask', { q: 'peloton', co: 'PTON' })],
  ])}${notes([NOTE.selected, NOTE.reason, ['The three lanes', 'first unpaid duplicates and splits, then unpaid amount spikes, then everything already paid. Within a lane: by reason, then by amount.' + (all ? ' The two worked examples close lane 3.' : '')], ['Duplicates', 'a monthly subscription can have the same amount 25 to 30 days apart and be fine.'], ...(all ? [NOTE.all] : [])])}`;
};

const LIMIT = 10000;
const MS_PER_DAY = 864e5;
/* one case: the invoice beside its neighbours (same company, same vendor, 30 days either side) */
const addDays = (s, n) => new Date(utc(s).getTime() + n * MS_PER_DAY).toISOString().slice(0, 10);
const barRow = (r, max) => `<div class="row ${r.hit ? 'hit' : ''}" data-tip="${h(`${usd2.format(r.amount)}|${r.tip}`)}">`
  + `<span class="lb">${r.label}${r.tag ? ` <em>${r.tag}</em>` : ''}</span><span class="tr" aria-hidden="true">${seg(r.amount / max, r.hit ? '' : 'm')}</span>`
  + `<span class="vl">${usd0.format(r.amount)}</span></div>`;
const bars = (rows, max, line) => `<div class="near${line ? ' lined' : ''}" style="${line ? `--l:${(line / max).toFixed(4)}` : ''}">`
  + `${line ? `<p class="limit"><span>Approval limit ${usd0.format(line)}</span></p>` : ''}${rows.map(r => barRow(r, max)).join('')}</div>`;
const caseBar = (x, hit, tag) => ({ amount: x.amount, hit, tag, label: day(x.invoice_date), tip: `${x.invoice_number ? 'Invoice ' + x.invoice_number + ', ' : ''}dated ${date(x.invoice_date)}` });
const caseLine = x => [x.invoice_number ? `<span translate="no">${h(x.invoice_number)}</span>` : 'not in this mock', date(x.invoice_date),
  x.paid_on ? date(x.paid_on) : x.invoice_number ? 'not paid' : 'not in this mock', usd2.format(x.amount)];

/* a case drawn with every neighbour: the invoices its reason is about, against the others */
function neighboursTitle(r, group, rest) {
  if (r.first_kind === 'split_payment') {
    const days = (utc(group.at(-1).invoice_date) - utc(group[0].invoice_date)) / MS_PER_DAY + 1;
    return `${group.length} invoices in ${days} days add up to ${usd0.format(sum(group.map(x => x.amount)))}, each just under the limit`;
  }
  if (r.first_kind === 'duplicate_invoice') return `${group.length} of these ${r.near.length} invoices have the same amount`;
  const amounts = rest.map(x => x.amount);
  return `The other ${rest.length} invoices are ${usd0.format(Math.min(...amounts))} to ${usd0.format(Math.max(...amounts))}`;
}
function neighboursView(r) {
  const all = r.near, isSplit = r.first_kind === 'split_payment', isDup = r.first_kind === 'duplicate_invoice';
  const group = all.filter(x => isSplit ? x.reason_kinds.includes('split_payment') : isDup ? near(x.amount, r.amount) : x.is_case);
  const rest = all.filter(x => !group.includes(x)), max = isSplit ? LIMIT * 1.04 : Math.max(...all.map(x => x.amount));
  const tag = x => x.is_case ? 'this invoice' : group.includes(x) ? (isDup ? 'same amount' : 'selected too') : '';
  return {
    title: neighboursTitle(r, group, rest),
    sub: `${inv(all.length)} from ${h(r.vendor_name)} within 30 days of this one, this one included`,
    body: bars(all.map(x => caseBar(x, group.includes(x), tag(x))), max, isSplit ? LIMIT : 0),
    key: rest.length ? [isSplit ? 'Selected as one split' : isDup ? 'Same amount' : 'This invoice', 'Other invoices'] : null,
    rows: all.map(caseLine),
  };
}

/* a case drawn without its neighbours: the invoice beside what its reason compares it with */
function twinView(r, gap) {
  const was = addDays(r.invoice_date, -gap);
  const twin = POOL.find(x => x.ticker === r.ticker && x.vendor_name === r.vendor_name && x.invoice_date === was && near(x.amount, r.amount))
    || { amount: r.amount, invoice_date: was };
  return {
    title: `An invoice of the same amount came ${gap} ${gap === '1' ? 'day' : 'days'} earlier`, sub: 'The two invoices to compare, US dollars',
    body: bars([caseBar(twin, true, 'same amount'), caseBar(r, true, 'this invoice')], r.amount), rows: [twin, r].map(caseLine),
  };
}
function splitView(r, reason) {
  const g = POOL.filter(x => x.ticker === r.ticker && x.vendor_name === r.vendor_name && x.first_kind === 'split_payment').sort((a, b) => a.txn_id - b.txn_id);
  return {
    title: reason.replace(/\.$/, ''), sub: `${g.length === 1 ? 'This invoice' : `The ${g.length} of them this mock holds`}, US dollars`,
    body: bars(g.map(x => caseBar(x, true, x.id === r.id ? 'this invoice' : 'selected too')), LIMIT * 1.04, LIMIT), rows: g.map(caseLine),
  };
}
function spikeView(r, times) {
  const median = { amount: Math.round(r.amount / +times[1]), label: 'Median', tag: 'about', tip: 'Median of recent invoices, about' };
  return {
    title: `This invoice is ${times ? times[1] : 'many'} times the usual amount`,
    sub: 'Beside the median of the vendor’s recent invoices, US dollars; the median is worked back from the multiple',
    body: bars([caseBar(r, true, 'this invoice'), median], r.amount),
  };
}
function caseView(r) {
  if (r.near) return neighboursView(r);
  const t = why(r), m = t.match(/(\d+) days? earlier/), k = t.match(/^([\d.]+) times/);
  if (r.first_kind === 'duplicate_invoice' && m) return twinView(r, m[1]);
  if (r.first_kind === 'split_payment') return splitView(r, t);
  return spikeView(r, k);
}

/* the panels of a case page */
const caseTitle = (r, n, who) => !r.is_unpaid ? `Invoice ${n} from ${who} was paid on ${date(r.paid_on)}; look back at it when there is time.`
  : r.first_kind === 'amount_spike' ? `Confirm ${usd0.format(r.amount)} with ${who} before paying invoice ${n}.` : `Hold invoice ${n} from ${who} until it is compared with the others.`;
const caseFacts = r => `<dl class="facts"><div><dt>Company</dt><dd class="t">${h(r.co)}</dd></div>`
  + `<div><dt>${r.is_unpaid ? 'Due' : 'Paid'}</dt><dd class="t">${date(r.is_unpaid ? r.due_date : r.paid_on)}</dd></div></dl>`;
function caseBoard(r) {
  const v = caseView(r), key = v.key ? `<p class="key"><span><i></i>${v.key[0]}</span><span><i class="m"></i>${v.key[1]}</span></p>` : '';
  const trend = r.is_unpaid ? `Not paid yet, so it can still be held` : 'Already paid';
  return `<section class="board" aria-label="The invoice and its neighbours">
    <div><h2>${kindName(r.first_kind)}</h2><p class="hero mid">${usd2.format(r.amount)}</p><p class="trend">${trend}</p>
    ${caseFacts(r)}</div>
    <div><h2>${v.title}</h2><p class="note">${v.sub}</p>${v.body}${key}</div>
    ${v.rows ? nums('The invoice and its neighbours', ['Invoice', 'Dated', 'Paid', 'Amount'], v.rows) : ''}
  </section>`;
}
function caseReasons(r, k) {
  const title = r.reasons.length === 1 ? 'It was selected for one reason' : `It was selected for ${r.reasons.length} reasons`;
  const items = r.reasons.map((t, i) => `<li><b>${kindName(r.reason_kinds[i])}</b>${reasonText(t)}</li>`).join('');
  return `<section class="panel start"><h2>${title}</h2><ul class="whys">${items}</ul><p class="sub gap">${k.check}</p></section>`;
}
function caseRecords(r, n, who) {
  const method = r.payment_method ? [['Payment method', METHOD[r.payment_method] || h(r.payment_method)]] : [];
  const known = [['Company', h(r.company_name)], ['Vendor', who], ['Invoice', n], ['Dated', date(r.invoice_date)], ['Due', date(r.due_date)],
    ['Payment', r.is_unpaid ? 'Not paid yet' : `Paid ${date(r.paid_on)}`], ...method, ['Not in the data', 'Orders, goods receipts and approvals']];
  const items = known.map(([a, b]) => `<div><dt>${a}</dt><dd>${b}</dd></div>`).join('');
  return `<section class="plainlist" aria-labelledby="cl"><h2 id="cl">This is what the records hold</h2><dl class="known">${items}</dl></section>`;
}
function caseNext(c, r, k) {
  const mine = poolOf(c.key).filter(x => x.lane === r.lane), nx = mine.length > 1 ? mine[(mine.findIndex(x => x.id === r.id) + 1) % mine.length] : null;
  const next = nx ? [`Next in this lane: ${h(nx.vendor_name)}, ${usd0.format(nx.amount)}.`, 'Open the next one', url('exceptions/' + nx.id)]
    : [`This is the only one of its lane in this mock${S.co === 'ALL' ? '' : ' for ' + C[S.co].say}.`, 'See all entities', url('exceptions', { co: 'ALL' })];
  return nextBox([
    [k.check, r.is_unpaid ? 'See what falls due' : 'Back to the list', url(r.is_unpaid ? 'cash' : 'exceptions')],
    [r.is_unpaid ? k.then : 'If it should not have been paid, ask the vendor for a credit note.', 'Back to the list', url('exceptions')],
    next,
  ]);
}
function caseNotes(r) {
  const drawn = caseRows.map(x => `<a href="${url('exceptions/' + x.txn_id)}">${h(x.vendor_name)}</a>`).join(', ');
  return notes([
    NOTE.selected, ['Neighbours', 'invoices from the same vendor to the same company, dated up to 30 days before or after this one.'],
    ...(r.near ? [] : [['This case', `the five cases drawn with every neighbour are ${drawn}.`]]),
    ...(r.first_kind === 'split_payment' ? [['Approval limit', 'the $10,000 limit comes with the reason; who must approve above it is not in the data.']] : []),
  ]);
}
V.case = c => {
  const r = byId(S.sub), back = `<a class="back" href="${url('exceptions')}">${ic('back')}Exceptions</a>`;
  if (!r) {
    return `${madeUp}${back}<h1>There is no case with this number.</h1><p class="sub">Go back to the list and choose an invoice.</p>`
      + `<p><a class="btn" href="${url('exceptions')}">Back to the list</a></p>`;
  }
  const n = `<span translate="no">${h(r.invoice_number)}</span>`, who = h(r.vendor_name), k = KIND[r.first_kind];
  const ask = url('ask', r.vendor_name === 'Irwin-Wallace' ? { q: 'peloton', co: 'PTON' } : { a: r.id });
  return `${madeUp}${back}<div class="lead"><h1>${caseTitle(r, n, who)}</h1><a class="btn" href="${ask}">Ask about this</a></div>
  ${caseBoard(r)}
  <div class="two">
    ${caseReasons(r, k)}
    ${caseRecords(r, n, who)}
  </div>
  ${caseNext(c, r, k)}
  ${caseNotes(r)}`;
};

/* Knowledge graph: a flat picture of one company, in words; the picker on this page lists every company in the graph */
/* its late vendors, most invoices first, and one bar of their late and other invoices */
const lateVendors = G => [...G.late].sort((a, b) => b.invoice_count - a.invoice_count);
const lateBar = (x, max) => seg(x.paid_over_15_late_count / max, 'w') + seg((x.invoice_count - x.paid_over_15_late_count) / max, 'm');
const commonVendors = (G, top) => top ? top.shared_vendor_ids.map(id => G.sup.find(x => x.vendor_id === id)).sort((a, b) => b.invoice_count - a.invoice_count) : [];
const many = (n, one, more) => `${n} ${n === 1 ? one : more}`;
const wirePath = (y, flip) => `<path d="${flip ? `M0 50C50 50 50 ${y} 100 ${y}` : `M0 ${y}C50 ${y} 50 50 100 50`}"/>`;
const wires = (n, flip) => '<svg class="wires" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">'
  + Array.from({ length: n }, (_, i) => wirePath(((i + .5) / n * 100).toFixed(2), flip)).join('') + '</svg>';
const graphRules = who => '<section class="rules" aria-labelledby="ru"><h2 id="ru">A line is drawn only when one of these rules holds</h2><dl>'
  + '<div><dt>Shares vendors with</dt><dd>At least 8 different vendors sent invoices to both companies.</dd></div>'
  + `<div><dt>Pays late</dt><dd>At least half of ${who}’s invoices with that vendor were paid more than 15 days after the due date.`
  + ' An unpaid invoice counts as an invoice, not as late.</dd></div>'
  + `<div><dt>Supplier</dt><dd>The vendor sent ${who} at least one invoice, up to 31 Dec 2023.</dd></div></dl></section>`;

/* the four companies it shares the most vendors with by name, then the rest in at most three groups by vendors in common */
function shareGroups(s) {
  const rest = s.slice(4), counts = [...new Set(rest.map(x => x.shared_vendor_count))];
  const bands = counts.length <= 3 ? counts.map(n => [n, n]) : [[counts[0], counts[0]], [counts[1], counts[1]], [counts.at(-1), counts[2]]];
  const say = (lo, hi) => lo === hi ? `${lo}` : hi === lo + 1 ? `${lo} or ${hi}` : `${lo} to ${hi}`;
  const group = ([lo, hi]) => {
    const n = rest.filter(x => x.shared_vendor_count >= lo && x.shared_vendor_count <= hi).length;
    return [many(n, 'company', 'companies'), `${say(lo, hi)} in common with ${n === 1 ? 'it' : 'each'}`];
  };
  const named = s.slice(0, 4).map(x => [h(short(x.company_name)), `${x.shared_vendor_count} vendors in common`]);
  return s.length ? [...named, ...bands.map(group)] : [['No company', 'shares 8 or more vendors with it']];
}
function netBoard(G, late) {
  const who = h(short(G.name)), s = G.shares, left = shareGroups(s);
  const right = [...late.map(x => [h(x.vendor_name), `${x.paid_over_15_late_count} of ${x.invoice_count} invoices`, 'late']),
    [`${G.sup.length - late.length} other suppliers`, 'not paid late by this rule', '']];
  const leftItems = left.map(([a, b]) => `<li><b>${a}</b><span>${b}</span></li>`).join('');
  const rightItems = right.map(([a, b, k]) => `<li class="${k}"><b>${k ? ic('late') : ''}${a}</b><span>${b}${k ? ' paid over 15 days late' : ''}</span></li>`).join('');
  return `<section class="board net" aria-label="${who}, the companies it shares vendors with and the vendors it pays late">
    <div class="side"><h2>Shares vendors with ${many(s.length, 'company', 'companies')}</h2><ul style="--n:${left.length}">${leftItems}</ul></div>
    ${wires(left.length)}<p class="hub"><b>${who}</b><span>${G.sup.length} suppliers</span></p>${wires(right.length, true)}
    <div class="side"><h2>Pays ${many(late.length, 'supplier', 'suppliers')} late</h2><ul style="--n:${right.length}">${rightItems}</ul></div>
  </section>`;
}
function latePanel(G, late) {
  const who = h(short(G.name));
  if (!late.length) {
    return `<section class="panel"><h2>${who} pays none of its ${G.sup.length} suppliers late by this rule</h2>`
      + '<p class="sub">No vendor had at least half of its invoices paid more than 15 days after the due date.</p></section>';
  }
  const [first] = late, max = first.invoice_count;
  const share = x => x.invoice_count >= SHARE_MIN ? pct(x.paid_over_15_late_count, x.invoice_count) : `under ${SHARE_MIN} invoices`;
  const tip = x => `${x.paid_over_15_late_count} of ${x.invoice_count}|${x.vendor_name}, ${CATEGORY[x.category].toLowerCase()}`;
  const rows = late.map(x => row(h(x.vendor_name), lateBar(x, max), `${x.paid_over_15_late_count} of ${x.invoice_count}`, share(x), '', tip(x))).join('');
  const figures = nums(`Vendors ${who} pays late`, ['Vendor', 'Category', 'Invoices', 'Paid over 15 days late'],
    late.map(x => [h(x.vendor_name), CATEGORY[x.category], x.invoice_count, x.paid_over_15_late_count]));
  return `<section class="panel"><h2>${h(first.vendor_name)} has the most late payments: ${first.paid_over_15_late_count} of ${first.invoice_count} invoices</h2>`
    + `<p class="sub">Invoices from the ${late.length === 1 ? 'vendor' : `${late.length} vendors`} paid late, number of invoices</p><div class="bars wide grow">${rows}</div>`
    + `<p class="key"><span><i class="w"></i>Paid over 15 days late</span><span><i class="m"></i>Other invoices</span></p>${figures}</section>`;
}
function commonPanel(G, top, shared) {
  const who = h(short(G.name));
  if (!top) {
    return `<section class="panel"><h2>No company shares 8 or more vendors with ${who}</h2>`
      + '<p class="sub">A line needs at least 8 vendors that invoiced both companies.</p></section>';
  }
  const items = shared.map(x => `<li><b>${h(x.vendor_name)}</b><span>${int.format(x.invoice_count)}${x.paid_late_to ? ', paid late' : ''}</span></li>`).join('');
  return `<section class="panel"><h2>${who} and ${h(short(top.company_name))} have the most vendors in common: ${shared.length}</h2>`
    + `<p class="sub">The vendors that invoiced both, with ${who}’s number of invoices</p><ul class="names">${items}</ul></section>`;
}
function categoryPanel(G, s) {
  const who = h(short(G.name));
  const counts = G.sup.reduce((o, x) => ({ ...o, [x.category]: (o[x.category] || 0) + 1 }), {}), cats = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  const [[k1, n1], second] = cats, tie = second && second[1] === n1;
  const head = tie ? `${CATEGORY[k1]} and ${CATEGORY[second[0]].toLowerCase()} are ${who}’s widest categories: ${n1} suppliers each`
    : `${CATEGORY[k1]} is ${who}’s widest category: ${many(n1, 'supplier', 'suppliers')}`;
  const rows = cats.map(([k, n]) => row(CATEGORY[k], seg(n / n1), n)).join('');
  const figures = s.length ? nums(`Companies that share vendors with ${who}`, ['Company', 'Vendors in common'], s.map(x => [h(x.company_name), x.shared_vendor_count]),
    `Show ${s.length === 1 ? 'the company' : `all ${s.length} companies`} that share vendors with ${who}`) : '';
  return `<section class="panel"><h2>${head}</h2>`
    + `<p class="sub">Suppliers by category, number of vendors</p><div class="bars grow">${rows}</div>${figures}</section>`;
}
/* Hilton's next steps open its recorded Ask answers; another company's open the Ask page */
function graphNext(G, late, top, shared) {
  const who = h(short(G.name)), hilton = G.key === GRAPH_FIRST, ask = q => hilton ? url('ask', { q }) : url('ask');
  return nextBox([
    ...(late.length ? [[`Ask ${h(late[0].vendor_name)} whether the late payments cost ${who} a fee.`, hilton ? 'Ask which vendors are paid late' : 'Ask the agent', ask('late')]] : []),
    ...(top ? [[`${shared.length} vendors serve both ${who} and ${h(short(top.company_name))}, so a supply problem there reaches both.`, hilton ? 'Ask who shares vendors' : 'Ask the agent', ask('hilton')]] : []),
    ['See what falls due across all companies.', 'Open cash and payables', url('cash', { co: 'ALL' })],
  ]);
}
const graphNotes = () => notes([
  ['Pays late', 'is this page’s own rule. The Cash page’s “on time” is different: paid by the due date, with unpaid counted as late.'],
  ['Counts', 'all invoices up to 31 Dec 2023, from 1 Jan 2022.'], NOTE.shares, ['Lines', 'show that a rule holds. Their length and place mean nothing.'],
]);
/* the app page's graph-only view at the top, in this page's theme; until the health check says where the app page is,
   a short wait. Full screen opens the same view in a new tab. */
function graphFrame() {
  if (live === null && ASKS_SERVER) return '<section class="gframe wait"><p>Looking for the local server…</p></section>';
  const src = appPage(`?view=graph&theme=${S.t}#graph`);
  return `<section class="gframe"><iframe src="${src}" title="Interactive knowledge graph" loading="lazy"></iframe></section>
  <p class="gfull"><a href="${src}" target="_blank" rel="noopener">Open the graph full screen</a></p>`;
}
V.graph = () => {
  const G = graphOf(S.g), who = h(short(G.name)), s = G.shares, late = lateVendors(G), top = s[0], shared = commonVendors(G, top);
  const lede = `${who} shares vendors with ${many(s.length, 'company', 'companies')} and pays ${late.length} of its ${G.sup.length} suppliers late.`;
  const intro = `Pick any of the ${Object.keys(GRAPHS).length} companies in the list at the top to draw its own vendors and links. `
    + `<span translate="no">${h(G.name)}</span> is a real company; its vendors and payments are made up.`;
  const ask = G.key === GRAPH_FIRST ? `<a class="btn" href="${url('ask', { q: 'hilton' })}">Ask about Hilton</a>` : '';
  return `${lead('Companies, their vendors and the facts that link them', '', 'Drag to move the graph, scroll to zoom and select a node for its details.')}
  ${graphFrame()}
  <div class="lead explain"><h2>${lede}</h2>${ask}<p>${intro}</p></div>
  ${netBoard(G, late)}
  ${graphRules(who)}
  <div class="two">
    ${latePanel(G, late)}
    ${commonPanel(G, top, shared)}
  </div>
  ${categoryPanel(G, s)}
  ${graphNext(G, late, top, shared)}
  ${graphNotes()}`;
};
