// The top red flags: reason chips, company filter, sort, and a table that becomes cards on narrow screens.
import { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { Panel } from '@/components/Panel';
import { Button } from '@/components/ui/button';
import { fmt } from '@/lib/format';
import { durS, EASE, RISE_PX, staggerMs, useEntrance, useReducedMotion } from '@/lib/motion';
import { NO_REASON_LABEL, REASON_KINDS, reasonLabel } from '@/lib/reasons';
import type { FlagRow, RedflagsShape } from '@/lib/types';
import { companyFlagged, countParts, kindTotal, listing, SORT_OPTIONS, sortRows, tieNote, type KindFilter, type Sort, type SortKey } from './flagRows';
import { Roll } from './Roll';

const MS_PER_S = 1000;
const ENTER_ROWS = 8;
const FLIP_CAP = 50;
const ROW_RISE_PX = RISE_PX / 2;
const ALL_COMPANIES = '';
const COLUMNS: { label: string; key: SortKey | null; right?: boolean }[] = [
  { label: 'Transaction', key: null }, { label: 'Company', key: null }, { label: 'Vendor', key: null },
  { label: 'Amount', key: 'amount', right: true }, { label: 'Invoice', key: 'invoice_date' }, { label: 'Paid', key: 'paid_on' },
  { label: 'Score', key: 'score', right: true }, { label: 'Reason', key: null },
];

type OpenCompany = (ticker: string, opener?: HTMLElement | null) => void;

interface RowProps { r: FlagRow; i: number; flip: boolean; enter: boolean; openCompany: OpenCompany }

function Row({ r, i, flip, enter, openCompany }: RowProps) {
  const reduced = useReducedMotion();
  const fade = durS('fast', reduced);
  return (
    <motion.tr
      layout={flip && !reduced ? 'position' : false}
      initial={enter && i < ENTER_ROWS ? { opacity: 0, y: ROW_RISE_PX } : false}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, transition: { duration: fade } }}
      transition={{ duration: fade, delay: staggerMs(i, 'items', reduced) / MS_PER_S, layout: { duration: durS('base', reduced), ease: EASE.move } }}
    >
      <td data-label="Transaction"><span className="flag-ico" aria-hidden="true">⚑</span><span className="num">{r.txn_id}</span><small>{r.invoice_number}</small></td>
      <td data-label="Company"><Button variant="link" onClick={(e) => openCompany(r.ticker, e.currentTarget)}>{r.ticker}</Button></td>
      <td data-label="Vendor">{r.vendor_name}</td>
      <td data-label="Amount" className="r">{fmt.usd(r.amount)}</td>
      <td data-label="Invoice">{fmt.date(r.invoice_date)}</td>
      <td data-label="Paid">{fmt.date(r.paid_on)}</td>
      <td data-label="Score" className="r">{fmt.score(r.score)}</td>
      <td data-label="Reason">
        {r.reasons.length === 0
          ? 'No rule reason; model score only'
          : <ul style={{ margin: 0, padding: 0, listStyle: 'none' }}>{r.reasons.map((t, k) => <li key={k}>{t}</li>)}</ul>}
      </td>
    </motion.tr>
  );
}

function Head({ sort, setSort }: { sort: Sort; setSort: (s: Sort) => void }) {
  const reduced = useReducedMotion();
  return (
    <thead>
      <tr>
        {COLUMNS.map((c) => {
          const active = c.key !== null && c.key === sort.key;
          const label = c.key === null ? c.label : (
            <button type="button" id={`sort-${c.key}`} onClick={() => setSort({ key: c.key as SortKey, dir: active ? (sort.dir === 1 ? -1 : 1) : -1 })}>
              {c.label}
              {active && (
                <motion.span aria-hidden="true" style={{ display: 'inline-block', marginLeft: 4 }} animate={{ rotate: sort.dir === -1 ? 0 : 180 }}
                  transition={{ duration: durS('fast', reduced) }}>↓</motion.span>
              )}
            </button>
          );
          return (
            <th key={c.label} scope="col" className={c.right ? 'r' : undefined}
              aria-sort={active ? (sort.dir === -1 ? 'descending' : 'ascending') : undefined}>{label}</th>
          );
        })}
      </tr>
    </thead>
  );
}

interface ControlsProps {
  filter: KindFilter;
  onFilter: (f: KindFilter) => void;
  tickers: string[];
  chosen: string;
  setTicker: (t: string) => void;
  sort: Sort;
  setSort: (s: Sort) => void;
}

/** The reason chips, the company filter and the sort choice above the table. */
function Controls({ filter, onFilter, tickers, chosen, setTicker, sort, setSort }: ControlsProps) {
  const isOn = (kind: string | null): boolean => filter !== null && filter.kind === kind;
  return (
    <div className="chips">
      <Button variant="chip" aria-pressed={filter === null} onClick={() => onFilter(null)}>All</Button>
      {[...REASON_KINDS, null].map((k) => (
        <Button key={k ?? 'none'} variant="chip" aria-pressed={isOn(k)} onClick={() => onFilter({ kind: k })}>
          {k === null ? NO_REASON_LABEL : reasonLabel(k)}
        </Button>
      ))}
      <label htmlFor="flt-company" className="sr">Company</label>
      <select id="flt-company" value={chosen} onChange={(e) => setTicker(e.target.value)}>
        <option value={ALL_COMPANIES}>All companies</option>
        {tickers.map((t) => <option key={t} value={t}>{t}</option>)}
      </select>
      <label htmlFor="flt-sort" className="sr">Sort by</label>
      <select id="flt-sort" value={`${sort.key}:${sort.dir}`} onChange={(e) => {
        const [key, dir] = e.target.value.split(':');
        setSort({ key: key as SortKey, dir: dir === '1' ? 1 : -1 });
      }}>
        {SORT_OPTIONS.flatMap((o) => [
          { v: `${o.key}:-1`, t: `${o.name}, ${o.high} first` },
          { v: `${o.key}:1`, t: `${o.name}, ${o.low} first` },
        ]).map((o) => <option key={o.v} value={o.v}>{o.t}</option>)}
      </select>
    </div>
  );
}

export interface FlagTableProps {
  redflags: RedflagsShape;
  filter: KindFilter;
  onFilter: (f: KindFilter) => void;
  openCompany: OpenCompany;
}

export function FlagTable({ redflags, filter, onFilter, openCompany }: FlagTableProps) {
  const [ticker, setTicker] = useState(ALL_COMPANIES);
  const [sort, setSort] = useState<Sort>({ key: 'score', dir: -1 });
  const base = listing(redflags, filter);
  const tickers = [...new Set(base.rows.map((r) => r.ticker))].sort();
  const chosen = tickers.includes(ticker) ? ticker : ALL_COMPANIES;
  const rows = sortRows(base.rows.filter((r) => chosen === ALL_COMPANIES || r.ticker === chosen), sort);
  const company = chosen === ALL_COMPANIES ? null : { ticker: chosen, total: companyFlagged(redflags, chosen) };
  const parts = countParts({
    listing: base, filter, shown: rows.length, listed: redflags.top_flags.rows.length,
    allTotal: redflags.top_flags.rows[0]?.total_rows ?? 0, ofKind: kindTotal(redflags, filter), company, sort,
  });
  const tie = tieNote(rows, sort);
  // Rows 1-8 fade in on the tab's first visit only; rows a filter or sort brings in later just move.
  const entrance = useEntrance();
  const [firstPaint, setFirstPaint] = useState(true);
  useEffect(() => { setFirstPaint(false); }, []);
  const enter = entrance && firstPaint;
  return (
    <Panel title="Top red flags" source={`${redflags.top_flags.query}: flagged invoices by score`} kind="q" id="flag-table">
      <Controls filter={filter} onFilter={onFilter} tickers={tickers} chosen={chosen} setTicker={setTicker} sort={sort} setSort={setSort} />
      <p className="note" aria-live="polite">
        <Roll value={rows.length} text={`${parts.before}${fmt.int(rows.length)}${parts.after}`} before={parts.before} after={parts.after} />
      </p>
      {tie !== null && <p className="note">{tie}</p>}
      <div className="tbl-wrap">
        <table className="flags">
          <caption className="sr">Top red flags</caption>
          <Head sort={sort} setSort={setSort} />
          <tbody>
            <AnimatePresence>
              {rows.map((r, i) => <Row key={r.txn_id} r={r} i={i} flip={rows.length <= FLIP_CAP} enter={enter} openCompany={openCompany} />)}
            </AnimatePresence>
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
