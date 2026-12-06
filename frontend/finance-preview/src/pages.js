/* pages: Overview, Cash and payables, Vendors and spend */
const V = {};
const yr = (c, y) => sum(c.months.filter(m => m.month.startsWith(y)).map(m => m.invoiced_amount));
const fact = (dt, dd, sub, icon = '') => `<div><dt>${icon ? ic(icon) : ''}${dt}</dt><dd>${dd}<span>${sub}</span></dd></div>`;
const none = (cls, text) => `<p class="${cls}">${text}</p>`;
const lead = (title, btn = '', sub = '') => `${madeUp}<div class="lead"><h1>${title}</h1>${btn}${sub ? `<p>${sub}</p>` : ''}</div>`;
const jump = (id, text) => `<a class="btn" href="#${id}" data-jump="${id}">${text}</a>`;

/* the balance at each month end */
function balance(c) {
  const full = c.months.filter(m => !m.start_up), v = full.map(m => m.closing_amount);
  const pts = c.months.map(m => ({ m: m.month.slice(0, 7), name: date(m.month_end), v: m.closing_amount, mute: m.start_up, note: m.start_up ? 'first months, not full' : '' }));
  return `<section class="panel"><h2>Since May 2022 the balance has moved between ${M(Math.min(...v))} and ${M(Math.max(...v))}</h2><p class="sub">Owed at each month end, 24 months, US dollars</p>
  ${months24('bal', { pts, fmt: M, axis: axisM, name: 'Owed at month end' })}<p class="key"><span><i></i>Owed</span><span><i class="m"></i>First months, not full</span></p>
  ${nums('Owed at month end', ['Month end', 'Owed'], c.months.map(m => [date(m.month_end) + (m.start_up ? ' (not full)' : ''), usd2.format(m.closing_amount)]))}</section>`;
}
/* the companies that owe most; the chosen one is added when it is not among them */
function owedBars(c) {
  const all = S.co === 'ALL', top = companies.slice(0, 8), own = companies.find(x => x.ticker === S.co), list = own && !top.includes(own) ? [...top.slice(0, 7), own] : top, max = top[0].open_amount;
  const worst = [...companies].sort((a, b) => b.overdue_amount - a.overdue_amount)[0];
  const title = all ? `${h(worst.name)} holds ${M(worst.overdue_amount)} of the ${M(c.late[1])} past due` : `${c.say} ranks ${companies.indexOf(own) + 1} of ${companies.length} by what it owes`;
  return `<section class="panel"><h2>${title}</h2><p class="sub">Owed by company, largest first; ${own && !top.includes(own) ? `the first 7 and ${c.say}` : 'the first 8'} of ${companies.length}, US dollars</p><div class="bars wide grow">${list.map(x => {
    const dim = !all && x !== own; return row(h(x.name), seg(x.overdue_amount / max, dim ? 'm' : 'w') + seg((x.open_amount - x.overdue_amount) / max, dim ? 'm' : ''), M(x.open_amount), `${rate(x.overdue_amount, x.open_amount)} past due`, dim ? 'dim' : '', `${usd2.format(x.open_amount)}|${x.company_name}: ${inv(x.open_count)}, ${usd2.format(x.overdue_amount)} past due`); }).join('')}</div>
  <p class="key"><span><i class="w"></i>Past due</span><span><i></i>Not due yet</span>${all ? '' : '<span><i class="m"></i>Other companies</span>'}</p>${nums('Owed by company', ['Company', 'Invoices', 'Owed', 'Past due'], [...companies.map(x => [h(x.company_name), num(x.open_count), cents(x.open_amount), cents(x.overdue_amount)]), [`All ${companies.length} companies`, int.format(C.ALL.open[0]), usd2.format(C.ALL.open[1]), usd2.format(C.ALL.late[1])]], `Show all ${companies.length} companies`).replace('class="nums"', 'class="nums list fig"')}</section>`;
}
const firstList = c => {
  const list = poolOf(c.key).filter(r => r.is_unpaid).slice(0, 5), rest = c.unp[0] - list.length;
  return `<section class="plainlist" aria-labelledby="lf"><h2 id="lf">Look at these first</h2><p class="sub">Not paid yet and selected for review, in review order</p><ol>${list.map(r => `<li><a class="it" href="${url('exceptions/' + r.id)}"><span class="t">${h(r.vendor_name)}${S.co === 'ALL' ? `<span class="for">, for ${h(r.co)}</span>` : ''}</span><span class="s">${why(r)} Due ${date(r.due_date)}.</span><span class="a">${usd0.format(r.amount)}</span><span class="g">${ic('next')}</span></a></li>`).join('')}${!list.length ? `<li class="it one"><span class="t">${c.unp[0] ? `${inv(c.unp[0])}, ${M(c.unp[1])}` : 'Nothing to check'}</span><span class="s">${c.unp[0] ? `Selected for an ${KIND.amount_spike.name.toLowerCase()}; the ${c.unp[0] === 1 ? 'row is' : 'rows are'} not in this mock.` : `No unpaid ${c.say} invoice is selected for review.`}</span></li>` : ''}</ol>${rest && list.length ? none('sub rest', `${int.format(rest)} more, counted in <a href="${url('exceptions')}">Exceptions</a>`) : ''}</section>`;
};

V.overview = c => {
  const up = c.open[1] - c.months.at(-1).opening_amount, year = c.open[1] - c.months[11].closing_amount, sgn = v => v >= 0 ? 'Up' : 'Down', pk = peakOf(c), I = C.INTU;
  return `${lead(`${c.say} owes ${M(c.open[1])} on ${inv(c.open[0])}; ${M(c.d30[1])} falls due within 30 days and ${M(c.late[1])} is past due.`, `<a class="btn" href="${url('exceptions')}">${c.unp[0] ? `Check ${inv(c.unp[0])}` : 'Open exceptions'}</a>`)}
  <section class="board" aria-label="Owed today and cash out">
    <div><h2>Owed on 31 Dec 2023</h2><p class="hero">${M(c.open[1])}</p><p class="trend"><span class="delta ${up < 0 ? 'dn' : ''}">${ic('up')}${sgn(up)} ${M(Math.abs(up))} since 30 Nov</span><br>${sgn(year)} ${M(Math.abs(year))} since 31 Dec 2022</p>
    <dl class="facts">${fact('Due in 7 days', M(c.d7[1]), `${inv(c.d7[0])}, to 6 Jan`)}${fact('Due in 30 days', M(c.d30[1]), `${inv(c.d30[0])}, to 29 Jan`)}${fact('Past due', M(c.late[1]), inv(c.late[0]), 'late')}</dl></div>
    ${strip(c)}
    ${nums('Cash out by week', ['Due', 'Invoices', 'Amount'], [['Past due', int.format(c.late[0]), usd2.format(c.late[1])], ...c.weeks.map(w => [span(w), num(w.count), cents(w.amount)]), ['Total owed', int.format(c.open[0]), usd2.format(c.open[1])]])}
  </section>
  <div class="two wide">${balance(c)}
    <section class="panel"><h2>December ${up >= 0 ? 'added' : 'took off'} ${M(Math.abs(up))}: ${up >= 0 ? 'more was invoiced than paid' : 'more was paid than invoiced'}</h2><p class="sub">How the balance moved, US dollars</p>${bridge(c)}${nums('December balance', ['Step', 'Amount'], [['Owed on 30 Nov', usd2.format(c.months.at(-1).opening_amount)], ['Invoiced in December', usd2.format(c.months.at(-1).invoiced_amount)], ['Paid in December', '−' + usd2.format(c.months.at(-1).paid_amount)], ['Owed on 31 Dec', usd2.format(c.open[1])]])}</section></div>
  <div class="two">${owedBars(c)}${firstList(c)}</div>
  ${nextBox([
    c.unp[0] ? [`${inv(c.unp[0])} (${M(c.unp[1])}) selected for review can still be held.`, 'Open the list', url('exceptions')] : [`No unpaid ${c.say} invoice is selected for review.`, 'See what was already paid', url('exceptions')],
    [pk ? `Plan ${M(c.d7[1])} for this week and ${M(c.wa[pk])} for the week of ${day(c.weeks[pk].from)}.` : `Plan ${M(c.d7[1])} for this week, the heaviest of the 13.`, 'Plan cash out', url('cash')],
    S.co === 'INTU' ? ['Ask who Intuit’s largest vendors are.', 'Ask about Intuit', url('ask', { q: 'its' })] : [`Intuit has ${I.late[0]} of its ${I.open[0]} open invoices past due.`, 'See Intuit’s cash page', url('cash', { co: 'INTU' })],
  ])}${notes([NOTE.owed, NOTE.due, NOTE.late, NOTE.run, NOTE.first, ...(S.co === 'ALL' ? [NOTE.all] : []), NOTE.selected])}`;
};

/* the pay calendar: a table with a bar in each row, so it needs no second table */
function calendar(c) {
  const max = Math.max(c.late[1], ...c.wa); let run = 0;
  const rows = [['Past due', c.late[1], c.late[0], 'due'], ...c.weeks.map((w, k) => [k ? span(w) : `This week, to ${day(w.to)}`, w.amount, w.count, ''])];
  return `<table class="cal grow" role="table"><caption class="vh">Cash out by week with the running total</caption><thead role="rowgroup"><tr role="row"><th scope="col" role="columnheader">Due</th><td aria-hidden="true"></td><th scope="col" role="columnheader">Invoices</th><th scope="col" role="columnheader">Amount</th><th scope="col" role="columnheader">In all by then</th></tr></thead><tbody role="rowgroup">${rows.map(([l, v, n, k]) => { run += v; return `<tr class="${k}" role="row"><th scope="row" role="rowheader">${k ? ic('late') : ''}${l}</th><td class="tr" aria-hidden="true">${seg(v / max)}</td><td role="cell">${num(n)}</td><td role="cell"><b>${amt(v)}</b></td><td role="cell">${M(run)}</td></tr>`; }).join('')}</tbody></table>`;
}
/* the first week end by which half of what is owed will have fallen due */
const halfWay = c => { let run = c.late[1]; for (const w of c.weeks) { run += w.amount; if (run >= c.open[1] / 2) return [w, run]; } return null; };
function onTime(c) {
  const pts = c.due.filter(d => !d.start_up).map(d => ({ m: d.month.slice(0, 7), name: month(d.month), v: d.due_count >= SHARE_MIN ? d.on_time_count / d.due_count : null, partial: d.is_partial, note: `${int.format(d.on_time_count)} of ${int.format(d.due_count)}${d.is_partial ? ', month not complete' : ''}` }));
  const last = c.due.at(-1), move = last.on_time_count / last.due_count - c.ot.on_time_count / c.ot.due_count;
  const p = v => Math.round(v * 100) + '%';
  return `<section class="panel"><h2>${move < -.1 ? `Only ${pct(last.on_time_count, last.due_count)} of invoices due in December were paid on time, against ${pct(c.ot.on_time_count, c.ot.due_count)} since 2022` : `${pct(c.ot.on_time_count, c.ot.due_count)} of invoices were paid on time; ${pct(c.ot.serious_late_count, c.ot.serious_due_count)} came more than 15 days late`}</h2><p class="sub">Share paid on or before the due date, by the month they were due</p>
  ${months24('ont', { pts, fmt: p, name: 'Paid on time by month due', max: 1, step: .25 })}<p class="key"><span><i></i>Paid on time</span><span><i class="m"></i>December, not complete</span></p>
  ${nums('Paid on time by month due', ['Month due', 'On time', 'Due', 'Share'], c.due.map(d => [month(d.month) + (d.is_partial ? ' (part)' : d.start_up ? ' (first months)' : ''), num(d.on_time_count), num(d.due_count), rate(d.on_time_count, d.due_count)]))}</section>`;
}
function daysToPay(c) {
  const pts = c.pay.filter(d => !d.start_up).map(d => ({ m: d.month.slice(0, 7), name: month(d.month), v: d.median_days_to_pay, note: `${inv(d.paid_count)} paid` }));
  const now = c.pay.at(-1).median_days_to_pay, was = c.pay[11].median_days_to_pay, dd = v => `${v} days`;
  return `<section class="panel"><h2>${Math.abs(now - was) < 3 ? `Half of December’s payments came within ${now} days of the invoice, about the same as a year before` : `Half of December’s payments came within ${now} days of the invoice; a year before it was ${was}`}</h2><p class="sub">Median days from invoice date to payment, by month paid</p>
  ${months24('dtp', { pts, fmt: dd, axis: v => int.format(v), name: 'Median days to pay by month paid' })}
  ${nums('Median days to pay', ['Month paid', 'Days', 'Invoices paid'], c.pay.filter(d => !d.start_up).map(d => [month(d.month), d.median_days_to_pay, int.format(d.paid_count)]))}</section>`;
}
function lateness(c) {
  const o = c.ot, max = o.due_count;
  const rows = [['On time', o.on_time_count, ''], ['Paid late', o.late_paid_count, 'w'], ['Past due, not paid', o.late_unpaid_count, 'w']];
  const sh = shares(rows.map(r => r[1]), 1);
  return `<section class="panel"><h2>${o.unpaid_over_15_days_late_count ? `${inv(o.unpaid_over_15_days_late_count)} not paid ${o.unpaid_over_15_days_late_count === 1 ? 'is' : 'are'} more than 15 days late; the oldest is ${o.oldest_unpaid_days_late} days` : `No unpaid invoice is more than 15 days late; the oldest is ${o.oldest_unpaid_days_late} days`}</h2><p class="sub">Every invoice due before 31 Dec 2023 (${int.format(max)}), by how it was paid</p><div class="bars grow">${rows.map(([l, n, k], i) => row(l, seg(n / max, k), num(n), n ? (max >= SHARE_MIN ? sh[i] : rate(n, max)) : '', '', `${int.format(n)} of ${int.format(max)}|${l}`)).join('')}</div>
  <p class="sub gap">More than 15 days late, paid or not: ${int.format(o.serious_late_count)} of ${int.format(o.serious_due_count)} (${rate(o.serious_late_count, o.serious_due_count)}).${c.key === 'ALL' ? ` Most late payments were close: ${int.format(MEAS.lateUpTo7[0])} of ${int.format(MEAS.lateUpTo7[1])} came 1 to 7 days late.` : ''}</p></section>`;
}
const agingPanel = c => {
  const a = c.aging, max = Math.max(...a.map(x => x[1][1])), over = sum(a.slice(2).map(x => x[1][0]));
  return `<section class="panel"><h2>${over ? `${inv(over)} ${over === 1 ? 'is' : 'are'} more than 30 days late` : 'Nothing is more than 30 days late'}</h2><p class="sub">Owed by how late it is, US dollars</p><div class="bars grow">${a.map(([l, [n, v]], i) => row(l, seg(v / max, i ? 'w' : ''), amt(v), n ? inv(n) : '', n ? '' : 'dim', n ? `${usd2.format(v)}|${l}, ${inv(n)}` : '')).join('')}</div><p class="key"><span><i class="w"></i>Past due</span><span><i></i>Not due yet</span></p>${nums('Owed by lateness', ['Group', 'Invoices', 'Amount'], a.map(([l, [n, v]]) => [l, n ? int.format(n) : 'none', v ? usd2.format(v) : 'none']))}</section>`;
};
const lateHead = c => table(R.overdue_head).filter(r => c.key === 'ALL' || r.ticker === c.key);
function lateList(c) {
  const rows = lateHead(c), o = MEAS.oldestLate[c.key];
  const title = !rows.length ? `The oldest past due ${c.say} invoice is ${o[0]} days late: ${usd2.format(o[1])}` : `${c.key === 'ALL' ? 'The 20 oldest' : `${rows.length} of ${c.say}’s oldest`} past due invoices, ${int.format(c.late[0])} in all`;
  return `<section class="plainlist" aria-labelledby="od" id="late" tabindex="-1"><div class="lhd"><h2 id="od">${title}</h2>${rows.length ? `<button class="btn quiet" type="button" data-csv>Download these ${rows.length} rows (CSV)</button>` : ''}</div>
  ${rows.length ? grid('Past due invoices, oldest first', [...(c.key === 'ALL' ? ['Company'] : []), 'Vendor', 'Invoice', 'Due', 'Days late', 'Amount'], rows.map(r => [...(c.key === 'ALL' ? [h(short(r.company_name))] : []), h(r.vendor_name), `<span translate="no">${h(r.invoice_number)}</span>`, date(r.due_date), r.days_late, usd2.format(r.amount)]), 'list late' + (c.key === 'ALL' ? ' co' : '')) : none('sub gap', `${c.say} has ${inv(c.late[0])} past due (${usd2.format(c.late[1])}). This mock lists the group’s 20 oldest, and none of them is ${c.say}’s.`)}</section>`;
}

V.cash = c => {
  const hw = halfWay(c), pk = peakOf(c), over = sum(c.aging.slice(2).map(x => x[1][0])), overAmt = sum(c.aging.slice(2).map(x => x[1][1]));
  return `${lead(`${c.say} must pay ${M(c.d7[1])} by 6 Jan and ${M(c.d30[1])} by 29 Jan, besides ${M(c.late[1])} already past due.`, jump('late', 'Go to the past due list'))}
  <section class="board" aria-label="What falls due and when">
    <div><h2>Due in 30 days</h2><p class="hero">${M(c.d30[1])}</p><p class="trend">${inv(c.d30[0])}, 31 Dec to 29 Jan</p>
    <dl class="facts">${fact('Due in 7 days', M(c.d7[1]), `${inv(c.d7[0])}, to 6 Jan`)}${fact('Past due', M(c.late[1]), inv(c.late[0]), 'late')}${fact('Owed in all', M(c.open[1]), inv(c.open[0]))}</dl></div>
    <div><h2>By ${day(hw[0].to)}, ${M(hw[1])} of the ${M(c.open[1])} owed will have fallen due, past due included</h2>${calendar(c)}</div>
  </section>
  <div class="two">${agingPanel(c)}${onTime(c)}</div>
  <div class="two">${daysToPay(c)}${lateness(c)}</div>
  ${lateList(c)}
  ${nextBox([
    over ? [`Pay or settle the ${inv(over)} (${M(overAmt)}) more than 30 days late.`, 'Go to the past due list', '#late'] : [`Pay the ${inv(c.late[0])} past due (${M(c.late[1])}).`, 'Go to the past due list', '#late'],
    [`Set aside ${M(c.wa[pk])} for ${pk ? `the week of ${day(c.weeks[pk].from)}` : 'this week'}, the heaviest.`, 'See it on the overview', url('overview')],
    c.unp[0] ? [`Check the ${inv(c.unp[0])} selected for review before ${c.unp[0] === 1 ? 'it is' : 'they are'} paid.`, 'Open exceptions', url('exceptions')] : [`No unpaid ${c.say} invoice is selected for review.`, 'See what was already paid', url('exceptions')],
  ])}
  ${notes([NOTE.due, NOTE.late, NOTE.run, NOTE.onTime, NOTE.serious, ['Days to pay', 'the middle value of days from invoice date to payment, over invoices paid in that month. Unpaid invoices are left out.'], ['First months', 'the data starts on 1 Jan 2022 with nothing owed, so the paid-on-time chart starts in Apr 2022 and the days-to-pay chart in May 2022.'], NOTE.shares, ...(S.co === 'ALL' ? [NOTE.all] : [])])}`;
};

/* Vendors and spend: data.json holds vendors for the group and NIKE; the other four have their largest vendor and top five */
function categories(c) {
  const cats = R.vendors.category_spend[c.key];
  if (cats) {
    const s = [...cats].sort((a, b) => b.spend_2023 - a.spend_2023), max = Math.max(...s.map(x => Math.max(x.spend_2022, x.spend_2023))), g = [...cats].sort((a, b) => (b.spend_2023 - b.spend_2022) - (a.spend_2023 - a.spend_2022))[0];
    return `<section class="panel"><h2>${CATEGORY[g.category]} grew most: ${M(g.spend_2023 - g.spend_2022)} more than in 2022</h2><p class="sub">Invoiced by category, largest first, US dollars</p><div class="bars grow">${s.map(x => row(CATEGORY[x.category], `<b class="pair">${seg(x.spend_2023 / max)}${seg(x.spend_2022 / max, 'm')}</b>`, M(x.spend_2023), `${M(x.spend_2022)} in 2022`, '', `${usd2.format(x.spend_2023)} in 2023|${CATEGORY[x.category]}: ${usd2.format(x.spend_2022)} in 2022`)).join('')}</div><p class="key"><span><i></i>2023</span><span><i class="m"></i>2022</span></p>${nums('Invoiced by category', ['Category', '2022', '2023'], s.map(x => [CATEGORY[x.category], usd2.format(x.spend_2022), usd2.format(x.spend_2023)]))}</section>`;
  }
  const all = yr(c, '2023'), sv = MEAS.services2023[c.key], rest = all - sv, max = Math.max(sv, rest);
  return `<section class="panel"><h2>Professional services took ${pct(sv, all)} of what ${c.say} was invoiced in 2023</h2><p class="sub">Invoiced in 2023, US dollars. The other seven categories are one bar for ${c.say} in this mock.</p><div class="bars grow">${row('Professional services', seg(sv / max), M(sv), pct(sv, all))}${row('Other seven categories', seg(rest / max, 'm'), M(rest), pct(rest, all))}</div></section>`;
}
function largest(c) {
  const all = yr(c, '2023'), v = R.vendors[c.key];
  if (v) {
    const t = table(v.top), five = sum(t.slice(0, 5).map(x => x.spend_12m)), max = t[0].spend_12m, g = c.key === 'ALL';
    return `<section class="panel"><h2>${g ? `${h(t[0].vendor_name)} is the largest vendor: ${pct(max, all)} of what the group was invoiced in 2023` : `Five vendors sent ${pct(five, all)} of what ${c.say} was invoiced in 2023`}</h2><p class="sub">Invoiced in 2023 by vendor, the ten largest, US dollars</p><div class="bars wide grow">${t.map((x, i) => row(h(x.vendor_name), seg(x.spend_12m / max, g || i < 5 ? '' : 'm'), M(x.spend_12m), g ? `${x.company_count} ${x.company_count === 1 ? 'company' : 'companies'}` : pct1(x.spend_12m, all), '', `${usd2.format(x.spend_12m)}|${x.vendor_name}, ${inv(x.invoice_count_12m)}`)).join('')}</div>${g ? '' : '<p class="key"><span><i></i>First five</span><span><i class="m"></i>Next five</span></p>'}${nums('Ten largest vendors', ['Vendor', 'Invoiced 2023'], t.map(x => [h(x.vendor_name), usd2.format(x.spend_12m)]))}</section>`;
  }
  const t = topSplit(c, all);
  return `<section class="panel"><h2>${h(t.name)} sent ${pct(t.one, all)} of what ${c.say} was invoiced in 2023</h2><p class="sub">Invoiced in 2023 by vendor, US dollars. Vendor rows in this mock cover the group and NIKE.</p><div class="bars wide grow">${topRows(t, ['Next four vendors', 'All other vendors'])}</div></section>`;
}
/* a company the vendor rows do not cover: its largest vendor, the next four and all others */
function topSplit(c, all) {
  const [name, one, five] = MEAS.top[c.key], parts = [one, five - one, all - five];
  return { name, one, five, parts, max: Math.max(...parts), sh: shares(parts) };
}
const topRows = (t, [next, others]) => [h(t.name), next, others]
  .map((label, i) => row(label, seg(t.parts[i] / t.max, i ? 'm' : ''), M(t.parts[i]), t.sh[i])).join('');
function vendorTable(c) {
  const v = R.vendors[c.key]; if (!v) return `<section class="plainlist"><h2>The vendor table covers the group and NIKE in this mock</h2><p class="sub gap"><a href="${url('vendors', { co: 'NKE' })}">See NIKE’s ten largest vendors</a></p></section>`;
  const g = c.key === 'ALL', t = table(v.top), late = t.filter(x => x.overdue_count).length;
  return `<section class="plainlist" aria-labelledby="vt"><h2 id="vt">${late} of the 10 largest vendors ${late === 1 ? 'has' : 'have'} invoices past due</h2>${grid('Ten largest vendors by what they invoiced in 2023', ['Vendor', 'Category', 'Invoices', 'Invoiced 2023', 'Open', 'Past due', g ? 'Companies' : 'Days to pay', 'Selected'], t.map(x => [h(x.vendor_name), CATEGORY[x.category], int.format(x.invoice_count_12m), usd2.format(x.spend_12m), x.open_count ? `${usd2.format(x.open_amount)} <span>${inv(x.open_count)}</span>` : 'none', x.overdue_count ? `${usd2.format(x.overdue_amount)} <span>${inv(x.overdue_count)}</span>` : 'none', g ? x.company_count : `${x.median_days_to_pay} <span>terms ${x.payment_terms_days}, ${x.paid_count_12m} paid</span>`, x.review_count ? `${x.review_count} <span>${x.review_unpaid_count ? `${x.review_unpaid_count} not paid` : 'all paid'}</span>` : 'none']), 'list')}</section>`;
}
const newRows = c => table(R.vendors.ALL.new_vendors).filter(x => c.key === 'ALL' || x.ticker === c.key).sort((a, b) => b.spend_12m - a.spend_12m);
function newVendors(c) {
  const all = newRows(c), n = new Set(all.map(x => x.vendor_id)).size, list = all.slice(0, 5), open = sum(all.map(x => x.open_count));
  const title = n ? `${n} ${n === 1 ? 'vendor was' : 'vendors were'} added in the last 90 days and sent ${M(sum(all.map(x => x.spend_12m)))}` : `No vendor was added for ${c.say} in the last 90 days`;
  return `<section class="plainlist" aria-labelledby="nv"><h2 id="nv">${title}</h2>${n ? `<p class="sub">${inv(sum(all.map(x => x.invoice_count_12m)))}, ${open ? `${int.format(open)} not paid yet` : 'all paid'}${all.length > 5 ? '; the five largest below' : ''}</p><ul>${list.map(x => `<li class="it"><span class="t">${h(x.vendor_name)}${c.key === 'ALL' ? `<span class="for">, for ${h(short(x.company_name))}</span>` : ''}</span><span class="s">${CATEGORY[x.category]}, added ${date(x.onboarded_on)}, ${inv(x.invoice_count_12m)}${x.open_count ? `, ${x.open_count} not paid` : ', all paid'}${x.review_count ? `, ${x.review_count} selected for review` : ''}</span><span class="a">${usd0.format(x.spend_12m)}</span></li>`).join('')}</ul>` : none('sub gap', 'Nothing to check here.')}</section>`;
}

V.vendors = c => {
  const a = yr(c, '2022'), b = yr(c, '2023'), sv = MEAS.services2023[c.key], nv = new Set(newRows(c).map(x => x.vendor_id)).size, vc = R.vendors[c.key] ? R.vendors[c.key].vendor_count : MEAS.vendorCount[c.key];
  const pts = c.months.map(m => ({ m: m.month.slice(0, 7), name: month(m.month), v: m.invoiced_amount, start: m.start_up, mute: m.month < '2023', note: inv(m.invoiced_count) + (m.start_up ? ', first months' : '') })), hi = [...c.months].sort((x, y) => y.invoiced_amount - x.invoiced_amount)[0];
  return `${lead(`${c.say} was invoiced ${M(b)} in 2023, ${b >= a ? 'up' : 'down'} ${M(Math.abs(b - a))} (${pct(Math.abs(b - a), a)}) on 2022; professional services took ${pct(sv, b)} of it.`, `<a class="btn" href="${url('ask', { q: 'its' })}">Ask about vendors</a>`)}
  <section class="board" aria-label="Invoiced per month">
    <div><h2>Invoiced in 2023</h2><p class="hero">${M(b)}</p><p class="trend"><span class="delta ${b < a ? 'dn' : ''}">${ic('up')}${b >= a ? 'Up' : 'Down'} ${M(Math.abs(b - a))} on 2022</span></p>
    <dl class="facts">${fact('Professional services', M(sv), `${pct(sv, b)} of what was invoiced`)}${fact('Vendors', int.format(vc), 'since 1 Jan 2022')}${fact('New vendors', nv ? int.format(nv) : 'none', 'last 90 days')}</dl></div>
    <div><h2>${month(hi.month)} was the highest month: ${M(hi.invoiced_amount)}</h2><p class="note">Invoiced per month, US dollars</p>${months24('inv', { pts, fmt: M, axis: axisM, name: 'Invoiced per month', bars: true })}<p class="key"><span><i class="s"></i>First months, Jan to Apr 2022</span><span><i class="m"></i>Rest of 2022</span><span><i></i>2023</span></p></div>
    ${nums('Invoiced per month', ['Month', 'Invoices', 'Invoiced'], c.months.map(m => [month(m.month) + (m.start_up ? ' (first months)' : ''), num(m.invoiced_count), cents(m.invoiced_amount)]))}
  </section>
  <div class="two">${categories(c)}${largest(c)}</div>
  ${newVendors(c)}
  ${vendorTable(c)}
  ${nextBox([
    nv ? [`Confirm the ${nv === 1 ? 'new vendor' : `${nv} new vendors`} before the next payment run.`, 'See what is open', url('cash')] : ['No new vendor to confirm.', 'See what is open', url('cash')],
    [`${c.say} has ${inv(c.rev[0])} selected for review since 1 Jan 2022, ${c.unp[0] ? `${int.format(c.unp[0])} not paid yet` : 'all paid'}.`, 'Open exceptions', url('exceptions')],
    ['See which companies share vendors and which vendors are paid late.', 'Open the knowledge graph', url('graph')],
  ])}${notes([['Invoiced', 'the sum of invoices by their date, paid or not. 2023 means invoices dated 1 Jan to 31 Dec 2023.'], ['First months', `the data starts on 1 Jan 2022; January 2022 holds ${int.format(c.months[0].invoiced_count)} invoices against ${int.format(c.months[12].invoiced_count)} in January 2023, so part of the rise on 2022 is the start of the data.`], ['Vendors', 'every vendor with at least one invoice dated 2022 or 2023.'], ['New vendor', 'added 0 to 90 days before 31 Dec 2023. One vendor can be new to more than one company.'], ['Days to pay', 'the median for that vendor, with its payment terms in days and the number of invoices paid in 2023. The group has none: medians of different companies do not add up.'], ['Selected', 'how many of the vendor’s invoices since 1 Jan 2022 were selected for review, and how many of those are not paid.'], ...(S.co === 'ALL' ? [NOTE.all] : []), NOTE.shares])}`;
};
