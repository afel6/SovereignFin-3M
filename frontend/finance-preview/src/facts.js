/* The figures about the payables come from data.json (as of 2023-12-31): the query rows, and under measures the few
   totals the rows do not print; anything else drawn from them is a sum, a difference or a share. Numbers typed into the
   scripts are dates, the rules of the checks (the $10,000 approval limit, day windows, the minimum invoices for a share)
   and how many rows a list or chart shows. A few counts in the wording are typed too and hold for this data.json only:
   the vendors and categories named in words, the Peloton and Hilton cases the Ask answers tell, the five cases drawn
   with every neighbour and the two worked examples in lane 3. The Knowledge graph figures of every company are under
   graph, written by graph_data.py. */
const R = JSON.parse(document.getElementById('rows').textContent);
const table = t => t.rows.map(r => Object.fromEntries(t.columns.map((c, i) => [c, r[i]])));
const sum = a => a.reduce((x, y) => x + y, 0), near = (a, b) => Math.abs(a - b) < 0.01;

/* measures.kinds: per reason, [selected, their amount, of those not paid yet, their amount], all entities */
const MEAS = R.measures;
const SAY = { ALL: 'The group', NKE: 'NIKE', PTON: 'Peloton', V: 'Visa', HSY: 'Hershey', INTU: 'Intuit' };
const KIND = {
  duplicate_invoice: { name: 'Looks like a duplicate', plural: 'invoices that look like duplicates', check: 'Put the two invoices side by side. A monthly subscription can look the same and be fine.', then: 'If it should be paid once, tell accounts payable which one to keep.' },
  split_payment: { name: 'Split payment', plural: 'split payments', check: 'Add the invoices together and check whether the sum needed a higher approval.', then: 'If they belong to one order, get the approval the sum needs before paying.' },
  amount_spike: { name: 'Amount spike', plural: 'amount spikes', check: 'Compare it with the order or contract, then ask the vendor to confirm the amount.', then: 'If the vendor confirms it, write down who did before paying.' },
  new_vendor_large: { name: 'New vendor, large invoice', plural: 'large invoices from new vendors', check: 'Check the vendor’s registration and who approved it.' },
  weekend_payment: { name: 'Paid on a weekend', plural: 'weekend payments', check: 'Ask who released the payment on that day.' },
};
const CATEGORY = { professional_services: 'Professional services', raw_materials: 'Raw materials', hardware: 'Hardware', software: 'Software', marketing: 'Marketing', logistics: 'Logistics', facilities: 'Facilities', travel: 'Travel' };
const METHOD = { wire: 'Wire transfer', ach: 'Bank transfer (ACH)', card: 'Card', check: 'Cheque' };
const PAGES = [['overview', 'Overview'], ['cash', 'Cash and payables'], ['vendors', 'Vendors and spend'], ['exceptions', 'Exceptions'], ['graph', 'Knowledge graph'], ['ask', 'Ask']];

/* plain names for the companies */
const FULL = { 'International Business Machines Corporation': 'IBM', 'Hilton Worldwide Holdings Inc.': 'Hilton', 'NIKE, Inc.': 'NIKE', 'Peloton Interactive, Inc.': 'Peloton', 'Eli Lilly and Company': 'Eli Lilly', 'AMC Entertainment Holdings, Inc.': 'AMC Entertainment', 'Intercontinental Exchange, Inc.': 'Intercontinental Exchange', 'The Goldman Sachs Group, Inc.': 'Goldman Sachs', 'UnitedHealth Group Incorporated': 'UnitedHealth', 'Advanced Micro Devices, Inc.': 'AMD', 'Chipotle Mexican Grill, Inc.': 'Chipotle' };
const short = n => FULL[n] || n.replace(/^The /, '').replace(/,? (Inc\.|Incorporated|Corporation|Company|Corp\.|Co\.|Limited|Ltd\.|& Co\.)$/, '');

const pair = o => [o.count, o.amount];
const companies = table(R.companies).map(c => ({ ...c, name: short(c.company_name) })).sort((a, b) => b.open_amount - a.open_amount);
const pick = (t, k) => table(t).filter(x => x.scope === k).sort((a, b) => a.month < b.month ? -1 : 1);
const C = Object.fromEntries(Object.keys(SAY).map(k => {
  const x = R.cash[k], steps = x.cash_out.steps, own = companies.find(c => c.ticker === k), lanes = R.review.lanes;
  return [k, {
    key: k, say: SAY[k], name: k === 'ALL' ? R.meta.group_name : SAY[k], whose: k === 'ALL' ? 'The group’s' : SAY[k] + '’s',
    open: pair(x.cards.open), d7: pair(x.cards.due_7), d30: pair(x.cards.due_30), late: pair(x.cards.overdue),
    aging: x.aging.map(b => [b.bucket.replace(/(\d)-(\d)/, '$1–$2'), [b.count, b.amount]]),
    weeks: steps, wa: steps.map(s => s.amount), wc: steps.map(s => s.count), later: pair(x.cash_out.later), ot: x.on_time,
    months: pick(R.months, k), pay: pick(R.days_to_pay, k), due: pick(R.on_time_by_due_month, k),
    rev: [k === 'ALL' ? R.review.total_rows : own.selected_count, MEAS.selectedAmount[k]],
    unp: k === 'ALL' ? [lanes[0].count + lanes[1].count, lanes[0].amount + lanes[1].amount] : [own.to_review_unpaid_count, own.to_review_unpaid_amount],
    high: MEAS.lane1[k],
  }];
}));

/* the Knowledge graph page: each company's suppliers ([vendor, invoices, paid over 15 days late, paid late by the rule]),
   the companies it shares at least 8 vendors with ([ticker, vendors in common]) and the vendors it shares with the first */
const GRAPH_VENDORS = new Map(table(R.graph.vendors).map(v => [v.vendor_id, v]));
const GRAPHS = Object.fromEntries(table(R.graph.companies).map(g => [g.ticker, g]));
const GRAPH_FIRST = 'HLT';
function graphOf(key) {
  const g = GRAPHS[key];
  const sup = g.suppliers.map(([id, n, late, flag]) => ({ ...GRAPH_VENDORS.get(id), invoice_count: n, paid_over_15_late_count: late, paid_late_to: flag }));
  const shares = g.shares.map(([k, n], i) => ({ ticker: k, company_name: GRAPHS[k].company_name, shared_vendor_count: n, shared_vendor_ids: i ? [] : g.top_shared_vendor_ids }));
  return { key, name: g.company_name, sup, shares, late: sup.filter(x => x.paid_late_to) };
}

/* the invoices this mock holds a full row for */
const reviewRows = [...table(R.review.head), ...table(R.review.lane_2_first), ...table(R.review.lane_3_first)];
const caseRows = R.cases.map(c => { const n = table(c.neighbours), me = n.find(x => x.is_case); return { ...me, lane: c.lane, ticker: c.ticker, company_name: c.company_name, vendor_id: c.vendor_id, vendor_name: c.vendor_name, first_kind: c.first_kind, near: n }; });
const POOL = [...reviewRows.map(r => caseRows.find(c => c.txn_id === r.txn_id) || r), ...caseRows.filter(c => !reviewRows.some(r => r.txn_id === c.txn_id))]
  .map(r => ({ ...r, id: String(r.txn_id), co: short(r.company_name) }));
const byId = id => POOL.find(x => x.id === id);
const poolOf = (k, lane) => POOL.filter(x => (k === 'ALL' || x.ticker === k) && (!lane || x.lane === lane));

/* not paid yet, by the first reason in review order: these parts add up to the total */
const dupRows = reviewRows.filter(r => r.lane === 1 && r.first_kind === 'duplicate_invoice');
const unpaidByReason = c => {
  const d = dupRows.filter(r => c.key === 'ALL' || r.ticker === c.key), dup = [d.length, sum(d.map(r => r.amount))];
  return [['amount_spike', [c.unp[0] - c.high[0], c.unp[1] - c.high[1]]], ['split_payment', [c.high[0] - dup[0], c.high[1] - dup[1]]], ['duplicate_invoice', dup], ['new_vendor_large', [0, 0]], ['weekend_payment', [0, 0]]].map(([k, [n, v]]) => [k, [n, n ? v : 0]]).sort((a, b) => b[1][1] - a[1][1]);
};
/* a reason as the checks wrote it, in plain words */
const reasonText = t => {
  let m;
  if ((m = t.match(/^Same amount as an invoice from this vendor (\d+) days earlier$/))) return `Same amount as an invoice from this vendor ${m[1]} ${m[1] === '1' ? 'day' : 'days'} earlier.`;
  if ((m = t.match(/^Amount is ([\d.]+)x the median/))) return `${m[1]} times the median of this vendor’s recent invoices.`;
  if ((m = t.match(/^(\d+) other invoices from this vendor within (\d+) days/))) return `${m[1]} other invoices from this vendor within ${m[2]} days, each just under the $10,000 approval limit.`;
  if ((m = t.match(/^New vendor \(onboarded (\d+) days/))) return `New vendor, added ${m[1]} days before the invoice, with an amount among this company’s largest 1%.`;
  return t + '.';
};
const why = r => reasonText(r.reasons[r.reason_kinds.indexOf(r.first_kind)] || r.reasons[0]);

/* self-check: the parts on screen add up to the totals on screen */
for (const c of Object.values(C)) {
  console.assert(near(c.late[1] + sum(c.wa) + c.later[1], c.open[1]) && c.late[0] + sum(c.wc) + c.later[0] === c.open[0], c.key + ': past due + 13 weeks + later = owed');
  console.assert(near(sum(c.aging.map(a => a[1][1])), c.open[1]), c.key + ': aging = owed');
  console.assert(near(c.months.at(-1).closing_amount, c.open[1]), c.key + ': last month end = owed');
  console.assert(near(sum(unpaidByReason(c).map(x => x[1][1])), c.unp[1]) && sum(unpaidByReason(c).map(x => x[1][0])) === c.unp[0], c.key + ': unpaid by reason = unpaid');
  console.assert(c.due.length && sum(c.due.map(d => d.due_count)) === c.ot.due_count, c.key + ': due months = due');
}
console.assert(near(sum(companies.map(c => c.open_amount)), C.ALL.open[1]) && sum(companies.map(c => c.to_review_unpaid_count)) === C.ALL.unp[0], 'companies = the group');
console.assert(near(sum(dupRows.map(r => r.amount)), MEAS.kinds.duplicate_invoice[3]) && dupRows.length === MEAS.kinds.duplicate_invoice[2], 'unpaid duplicates = data.json measures');
