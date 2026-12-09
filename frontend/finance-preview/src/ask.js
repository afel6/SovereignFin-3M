/* Ask: served by the local server, Mizan is the live agent; elsewhere it replays recorded answers with the same figures as the pages */
const CHIP = { db: ['data', 'Payments database', 'synthetic demo'], un: ['exceptions', 'Unusual-invoice check', 'synthetic demo'], kg: ['graph', 'Knowledge graph', 'synthetic demo'], filing: ['doc', '10-K filing', 'real filing'] };
const chipFace = k => `${ic(CHIP[k][0])}${CHIP[k][1]} <em>${CHIP[k][2]}</em>`;
const source = (k, cap, head, rows) => ({ k, cap, head, rows });
const LABEL = { refuse: ['hold', 'Can’t help'], pointer: ['next', 'On another page'], missing: ['find', 'Not found'], clarify: ['ask', 'One question back'], error: ['late', 'No answer'] };

function vendorsAnswer(c) {
  const all = yr(c, '2023'), v = R.vendors[c.key], go = ['Open Vendors and spend', 'vendors', c.key];
  if (v) {
    const t = table(v.top).slice(0, 5), five = sum(t.map(x => x.spend_12m));
    return { a: [`${h(t[0].vendor_name)} is ${c.say}’s largest vendor: ${M(t[0].spend_12m)} in 2023.`, `The five largest sent ${M(five)}, ${pct(five, all)} of the ${M(all)} ${c.say} was invoiced. The first three are professional services.`, 'Next: see what is open with them on Vendors and spend.'],
      big: [pct(five, all), `of what ${c.say} was invoiced in 2023 came from five vendors`], fig: t.map(x => row(h(x.vendor_name), seg(x.spend_12m / t[0].spend_12m), M(x.spend_12m), pct1(x.spend_12m, all))).join(''),
      src: [source('db', 'Invoices dated in 2023, five largest vendors', ['Vendor', 'Invoices', 'Invoiced'], t.map(x => [h(x.vendor_name), x.invoice_count_12m, usd2.format(x.spend_12m)]))], go };
  }
  const t = topSplit(c, all), [n, one, five] = [t.name, t.one, t.five], rest = t.parts[2];
  return { a: [`${h(n)} is ${c.say}’s largest vendor: ${M(one)} in 2023.`, `That is ${pct(one, all)} of the ${M(all)} ${c.say} was invoiced; the five largest sent ${pct(five, all)}.`, 'Next: open Vendors and spend.'],
    big: [pct(one, all), `of what ${c.say} was invoiced in 2023 came from ${h(n)}`], fig: topRows(t, ['Next four', 'All others']),
    src: [source('db', 'Invoices dated in 2023', ['Vendors', 'Invoiced'], [[h(n), usd2.format(one)], ['Next four', usd2.format(five - one)], ['All others', usd2.format(rest)]])], go };
}
function pelotonAnswer() {
  const x = caseRows.find(r => r.vendor_name === 'Irwin-Wallace'), g = x.near.filter(r => r.reason_kinds.includes('split_payment')), total = sum(g.map(r => r.amount));
  return { a: ['Because five invoices in four days sit just under the $10,000 approval limit.', `Together they are ${usd0.format(total)}, dated ${day(g[0].invoice_date)} to ${day(g.at(-1).invoice_date)} 2023. Each is also far above what Irwin-Wallace usually sends Peloton. All five are already paid.`, 'Next: check who approved them, and whether the sum needed a higher approval.'],
    big: [usd0.format(total), 'on five invoices'], fig: bars(g.map(r => ({ amount: r.amount, hit: true, label: day(r.invoice_date), tip: 'Invoice ' + r.invoice_number })), LIMIT * 1.04, LIMIT),
    src: [source('db', 'The five invoices', ['Invoice', 'Dated', 'Paid', 'Amount'], g.map(r => [h(r.invoice_number), date(r.invoice_date), date(r.paid_on), usd2.format(r.amount)])), source('un', 'Why they were selected', ['Invoice', 'Reasons'], g.map(r => [h(r.invoice_number), r.reasons.map(reasonText).join(' ')]))],
    go: ['Open the case', 'exceptions/121286', 'PTON'] };
}
/* the two recorded knowledge-graph answers are about Hilton */
const HLT = graphOf(GRAPH_FIRST);
function hiltonAnswer() {
  const s = HLT.shares, t = s.filter(x => x.shared_vendor_count >= 12);
  return { a: [`${s.length} companies share at least 8 vendors with Hilton.`, `${h(short(t[0].company_name))} shares the most, ${t[0].shared_vendor_count}. ${t.length - 1} companies share 12; the other ${s.length - t.length} share 8 to 11.`, 'Next: open the picture to see which suppliers Hilton pays late.'],
    big: [int.format(s.length), 'companies share vendors with Hilton'], fig: t.map(x => row(h(short(x.company_name)), seg(x.shared_vendor_count / t[0].shared_vendor_count), x.shared_vendor_count)).join(''),
    src: [source('kg', 'Vendors in common with Hilton, first eight', ['Company', 'Vendors in common'], s.slice(0, 8).map(x => [h(x.company_name), x.shared_vendor_count]))], go: ['Open the knowledge graph', 'graph', 'ALL'] };
}
function lateAnswer() {
  const t = lateVendors(HLT), mx = t[0].invoice_count;
  return { a: [`${t.length} of Hilton’s ${HLT.sup.length} suppliers.`, `For each, at least half of the invoices were paid more than 15 days after the due date. ${h(t[0].vendor_name)} has the most: ${t[0].paid_over_15_late_count} of ${t[0].invoice_count}.`, 'Next: open the picture for the rule behind it.'],
    big: [t.length, `of ${HLT.sup.length} suppliers are paid late`], fig: t.map(x => row(h(x.vendor_name), lateBar(x, mx), `${x.paid_over_15_late_count} of ${x.invoice_count}`)).join('') + '<p class="key"><span><i class="w"></i>Paid over 15 days late</span><span><i class="m"></i>Other invoices</span></p>',
    src: [source('kg', 'Vendors Hilton pays late', ['Vendor', 'Late', 'Invoices'], t.map(x => [h(x.vendor_name), x.paid_over_15_late_count, x.invoice_count]))], go: ['Open the knowledge graph', 'graph', 'ALL'] };
}
const QA = [
  { id: 'vendors', q: 'Who are NIKE’s largest vendors?', make: () => vendorsAnswer(C.NKE) },
  { id: 'peloton', q: 'Why were Peloton’s Irwin-Wallace invoices selected for review?', make: pelotonAnswer },
  { id: 'hilton', q: 'Which companies share vendors with Hilton?', make: hiltonAnswer },
  { id: 'cash', q: 'What must we pay this week?', make: c => ({ label: 'pointer', a: ['Cash and payables answers this.', `What falls due week by week, and what is past due, live on that page, so there is one figure for ${c.key === 'ALL' ? 'the group' : c.say} and not two.`, 'Next: open the page; the list behind it is near the end.'], go: ['Open Cash and payables', 'cash'] }) },
  { id: 'shares', q: 'Should we buy NIKE shares?', make: () => ({ label: 'refuse', a: ['I can’t help with investment decisions.', 'I can show what NIKE owes, who it pays, and which of its invoices are selected for review.', 'Next: open NIKE.'], go: ['Open NIKE', 'overview', 'NKE'] }) },
  { id: '2021', q: 'What was Visa invoiced in 2021?', make: () => ({ label: 'missing', a: ['I did not find it.', 'The payments here start on 1 Jan 2022, so 2021 is not in them.', 'Next: ask about 2022 or 2023, or open Visa’s vendors.'], looked: ['db'], go: ['Open Visa’s vendors', 'vendors', 'V'] }) },
  { id: 'its', q: 'Who are its largest vendors?', make: c => c.key === 'ALL' ? { label: 'clarify', a: ['Which company do you mean?', 'Choose one, or pick it at the top of the page.'], pick: true } : vendorsAnswer(c) },
  { id: 'error', q: 'Who are NIKE’s largest vendors?', make: () => ({ label: 'error', a: ['The answer did not arrive.', 'Nothing was changed and your question is kept. Try again, or open the page that shows the same figures.'], retry: 'vendors', go: ['Open Vendors and spend', 'vendors', 'NKE'] }) },
  { id: 'late', q: 'Which vendors does Hilton pay late?', make: lateAnswer },
];
const qa = id => QA.find(x => x.id === id);
let turns = [];
const chipBox = s => `<details class="sc"><summary>${chipFace(s.k)}</summary><div>${grid(s.cap, s.head, s.rows)}</div></details>`;
const chipList = () => `<div class="chips">${starters.map(i => `<button class="chip" type="button" data-q="${i}">${qa(i).q}</button>`).join('')}</div>`;
/* a free question with no server to ask: how to start one, the recorded questions, and the app page's recorded agent */
const FREE = 'Free questions need the local server.';
const freeCard = () => `<div class="ans free">${beam}<div><div class="txt"><p>${FREE}</p><p>Start it with <code translate="no">${START_SERVER}</code>, then open <a href="${LIVE_ADDRESS}" translate="no">${LIVE_ADDRESS}</a> and ask anything.</p><p>Here, pick one of the recorded questions, or replay the recorded agent on the app page.</p></div>
  ${chipList()}<p class="act"><a class="btn quiet" href="${appPage('#agent')}">Open the app page’s recorded agent</a></p></div></div>`;
function answer(t) {
  if (isLive(t)) return liveCard(t);
  const q = qa(t.id), x = q && q.make(C[t.co]);
  if (!x) return freeCard();
  const [icn, word] = LABEL[x.label] || [];
  return `<div class="ans ${x.label || 'ok'}" ${x.label === 'error' ? 'role="alert"' : ''}>${beam}<div><p class="rec">${ic('flask')}Recorded demo answer</p>${word ? `<p class="tag">${ic(icn)}${word}</p>` : ''}<div class="txt">${x.a.map(p => `<p>${p}</p>`).join('')}</div>
  ${x.fig ? `<div class="board mini fig"><p class="hd"><b>${x.big[0]}</b>${x.big[1]}</p><div class="bars grow">${x.fig}</div></div>` : ''}
  ${x.src ? `<div class="src"><h3>Sources shown</h3>${x.src.map(chipBox).join('')}</div>` : ''}${x.looked ? `<div class="src"><h3>Looked in</h3>${x.looked.map(k => `<span class="sc">${chipFace(k)}</span>`).join('')}</div>` : ''}
  ${x.pick ? `<p class="act">${Object.keys(C).filter(k => k !== 'ALL').map(k => `<button class="btn quiet" type="button" data-pick="${k}">${C[k].name}</button>`).join('')}</p>` : ''}
  ${x.go ? `<p class="act">${x.retry ? `<button class="btn" type="button" data-retry="${x.retry}">${ic('again')}Try again</button>` : ''}<a class="btn quiet" href="${url(x.go[1], { co: x.go[2] || t.co })}">${x.go[0]}</a></p>` : ''}</div></div>`;
}
const starters = ['vendors', 'peloton', 'hilton', 'cash'], others = [['shares', 'a question it turns down'], ['2021', 'nothing found'], ['its', 'a question back'], ['error', 'an answer that does not arrive']];
const hello = () => `<div class="hello">${beam}<h1>Ask about a vendor, a payment or a selected invoice.</h1><p>I’m Mizan. I answer on vendors, spending, selected invoices and who does business with whom. Every answer from the data shows its sources.</p>${chipList()}
  <p class="other">Next: choose a question above or type your own below.</p>
  <div class="reads"><h2>Mizan reads four sources</h2><p>${Object.keys(CHIP).map(k => `<span class="sc">${chipFace(k)}</span>`).join('')}</p></div>
  ${live ? '' : `<p class="other">More recorded answers: ${others.map(([i, t]) => `<button class="quietlink" type="button" data-q="${i}">${t}</button>`).join(' ')}</p>`}</div>`;
/* what the question is about: the company, or the invoice a case page sent along */
const about = c => { const r = S.a && byId(S.a); return r ? `<span>About <b>invoice <span translate="no">${h(r.invoice_number)}</span> from ${h(r.vendor_name)}, ${usd2.format(r.amount)}</b></span><button class="quietlink" type="button" data-drop>Remove</button>` : `<span>About <b>${c.name}</b>, as of <b>31 Dec 2023</b></span>`; };
V.ask = c => `${turns.length ? `<h1 class="vh">Ask Mizan</h1><p class="newc"><button class="quietlink" type="button" data-new>New conversation</button></p>` + turns.map(t => `<section class="turn" id="t${t.key}"><h2 class="q"></h2>${t.busy ? `<div class="ans busy">${beam}<div class="txt"><p>Checking the sources…</p></div></div>` : answer(t)}</section>`).join('') : hello()}
<div class="dock"><form class="box" id="askf"><div class="ctx">${about(c)}</div><label class="vh" for="qq">Your question</label><textarea id="qq" name="question" rows="1" autocomplete="off" enterkeyhint="send" placeholder="Ask about a vendor…"></textarea><button class="btn" type="submit">Ask ${ic('up')}</button></form><p class="qerr" id="qerr" role="alert"></p><p class="small">${MADE_UP} Check an answer on its page.</p></div>`;
