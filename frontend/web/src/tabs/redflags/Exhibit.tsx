// Exhibit A: one flagged case drawn as bars, with the approval limit and a red-pen ring round the flagged bars.
import { motion } from 'motion/react';
import { Mark } from '@/components/Mark';
import { Button } from '@/components/ui/button';
import { fmt } from '@/lib/format';
import { DUR_MS, dur, durS, EASE, staggerMs, useEntrance } from '@/lib/motion';
import type { Exhibit as ExhibitData, ExhibitRow, HeatmapRow, WindowRow } from '@/lib/types';

const W = 440;
const H = 190;
const TOP = 24;
const BASE = 150;
const LIMIT_HEADROOM = 1.08;
const MS_PER_DAY = 86_400_000;
const MS_PER_S = 1000;
const BARS_AT_S = 0.2;
const LIMIT_AT_S = 0.7;
const RING_AT_S = 1.1;
const RING_MS = 500;
const RING_PAD = 8;
const RING_WIDTH = 1.5;
/** A bar takes this share of its slot, with this share of the slot left empty before it. */
const BAR_INSET = 0.18;
const BAR_WIDTH = 0.64;
const FLAGGED_LABEL_DROP = 15;
const UNFLAGGED_LABEL_RISE = 5;
const LIMIT_LABEL_RISE = 6;
const INVOICE_LABEL_DROP = 15;
const DATE_LABEL_DROP = 29;
const RING_BELOW_BASE = 4;

const dayMs = (d: string): number => Date.parse(`${d}T00:00:00Z`);

export interface ExhibitProps {
  exhibit: ExhibitData | null | undefined;
  note: string | undefined;
  heatmap: HeatmapRow[];
  /** The model's windows; the case is tagged with the one its anchor's event date falls in. */
  windows: readonly WindowRow[] | undefined;
  openCompany: (ticker: string, opener?: HTMLElement | null) => void;
}

const WINDOW_TAG: Record<string, string> = {
  train: 'Training window', validation: 'Validation window', test: 'Held-out test window',
};

/** True when `date` lies in the window; a null bound is open, and a bound is compared at its own precision (a month
 * bound takes the whole month). */
function inWindow(date: string, w: WindowRow): boolean {
  return (w.start === null || date.slice(0, w.start.length) >= w.start) && (w.end === null || date.slice(0, w.end.length) <= w.end);
}

/** The tag of the window the anchor's event date (payment date, else invoice date) falls in; null when unknown. */
function windowTag(exhibit: ExhibitData, windows: readonly WindowRow[] | undefined): string | null {
  const anchor = exhibit.rows.find((r) => r.txn_id === exhibit.anchor_txn_id);
  if (!anchor || !windows) return null;
  const at = windows.find((w) => inWindow(anchor.paid_on ?? anchor.invoice_date, w));
  return at && Object.hasOwn(WINDOW_TAG, at.window) ? WINDOW_TAG[at.window] : null;
}

/** The ticker with the most flagged invoices over all heatmap months (ties by ticker). */
function topTicker(rows: HeatmapRow[]): string | null {
  const totals = new Map<string, number>();
  for (const r of rows) totals.set(r.ticker, (totals.get(r.ticker) ?? 0) + r.flagged_count);
  let best: [string, number] | null = null;
  for (const [t, n] of totals) {
    if (best === null || n > best[1] || (n === best[1] && t < best[0])) best = [t, n];
  }
  return best === null ? null : best[0];
}

function sortRows(rows: ExhibitRow[]): ExhibitRow[] {
  return [...rows].sort((a, b) => (a.invoice_date < b.invoice_date ? -1 : a.invoice_date > b.invoice_date ? 1 : a.txn_id - b.txn_id));
}

interface BarBox { r: ExhibitRow; i: number; x: number; w: number }
type YOf = (v: number) => number;

function Bar({ b, y, still }: { b: BarBox; y: YOf; still: boolean }) {
  const { r, i, x, w } = b;
  const delay = BARS_AT_S + staggerMs(i, 'items', still) / MS_PER_S;
  const top = y(r.amount);
  const mid = x + w / 2;
  return (
    <g>
      <motion.rect
        x={x} y={top} width={w} height={BASE - top} rx={1}
        className={r.flagged ? 'b-risk' : 'b-off'}
        style={{ transformBox: 'fill-box', transformOrigin: 'bottom' }}
        initial={still ? false : { scaleY: 0 }} animate={{ scaleY: 1 }}
        transition={{ duration: durS('slow', still), delay, ease: EASE.out }}
      />
      <motion.text
        x={mid} y={r.flagged ? top + FLAGGED_LABEL_DROP : top - UNFLAGGED_LABEL_RISE} textAnchor="middle" className={r.flagged ? 'in' : undefined}
        initial={still ? false : { opacity: 0 }} animate={{ opacity: 1 }}
        transition={{ duration: durS('fast', still), delay: delay + DUR_MS.slow / MS_PER_S / 2 }}
      >
        {r.flagged ? fmt.int(Math.round(r.amount)) : 'not flagged'}
      </motion.text>
      <text x={mid} y={BASE + INVOICE_LABEL_DROP} textAnchor="middle">{r.invoice_number}</text>
      <text x={mid} y={BASE + DATE_LABEL_DROP} textAnchor="middle">{fmt.date(r.invoice_date).replace(/, \d{4}$/, '')}</text>
    </g>
  );
}

function LimitLine({ at, threshold, still }: { at: number; threshold: number; still: boolean }) {
  return (
    <>
      <motion.line
        x1={0} x2={W} y1={at} y2={at} className="limit"
        style={{ transformBox: 'fill-box', transformOrigin: 'left' }}
        initial={still ? false : { scaleX: 0 }} animate={{ scaleX: 1 }}
        transition={{ duration: dur('story', still) / 2 / MS_PER_S, delay: LIMIT_AT_S, ease: EASE.out }}
      />
      <text x={W} y={at - LIMIT_LABEL_RISE} textAnchor="end" className="lbl">{`$${fmt.int(threshold)} approval limit`}</text>
    </>
  );
}

/** The flagged bars in runs of neighbours: a ring goes round each run, so no unflagged bar sits inside one. */
function flaggedRuns(bars: readonly BarBox[]): BarBox[][] {
  return bars.reduce<BarBox[][]>((runs, b, i) => {
    if (!b.r.flagged) return runs;
    const last = runs[runs.length - 1];
    const joins = last !== undefined && i > 0 && bars[i - 1].r.flagged;
    return joins ? [...runs.slice(0, -1), [...last, b]] : [...runs, [b]];
  }, []);
}

function Ring({ bars, y, still }: { bars: BarBox[]; y: YOf; still: boolean }) {
  const left = Math.min(...bars.map((b) => b.x)) - RING_PAD / 2;
  const right = Math.max(...bars.map((b) => b.x + b.w)) + RING_PAD / 2;
  const top = Math.min(...bars.map((b) => y(b.r.amount))) - RING_PAD;
  return (
    <motion.path
      d={`M${left} ${top} H${right} V${BASE + RING_BELOW_BASE} H${left} Z`}
      fill="none" strokeLinejoin="round" style={{ stroke: 'var(--risk)', strokeWidth: RING_WIDTH }}
      initial={still ? false : { pathLength: 0 }} animate={{ pathLength: 1 }}
      transition={{ duration: still ? 0 : RING_MS / MS_PER_S, delay: RING_AT_S, ease: EASE.out }}
    />
  );
}

function Chart({ rows, threshold }: { rows: ExhibitRow[]; threshold: number | null }) {
  // Still (final state at once) under reduced motion and on a return to the tab.
  const still = !useEntrance();
  const max = Math.max(1, threshold === null ? 0 : threshold * LIMIT_HEADROOM, ...rows.map((r) => r.amount));
  const y: YOf = (v) => BASE - (v / max) * (BASE - TOP);
  const bw = W / Math.max(rows.length, 1);
  const bars = rows.map((r, i) => ({ r, i, x: i * bw + bw * BAR_INSET, w: bw * BAR_WIDTH }));
  const flagged = bars.filter((b) => b.r.flagged);
  const n = flagged.length;
  const limit = threshold === null ? '' : ` and ${fmt.word(n, 'sits', 'sit')} just under the ${fmt.usd(threshold)} approval limit`;
  const label = `${fmt.count(rows.length, 'invoice')} from one vendor; ${n} ${fmt.word(n, 'is', 'are')} flagged${limit}.`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" width="100%" aria-label={label}>
      {bars.map((b) => <Bar key={b.r.txn_id} b={b} y={y} still={still} />)}
      {threshold !== null && <LimitLine at={y(threshold)} threshold={threshold} still={still} />}
      {flaggedRuns(bars).map((run) => <Ring key={run[0].r.txn_id} bars={run} y={y} still={still} />)}
    </svg>
  );
}

function Case({ exhibit, windows, openCompany }: Pick<ExhibitProps, 'windows' | 'openCompany'> & { exhibit: ExhibitData }) {
  const rows = sortRows(exhibit.rows);
  const flagged = rows.filter((r) => r.flagged);
  const n = flagged.length;
  const dates = flagged.map((r) => dayMs(r.invoice_date));
  const days = n === 0 ? 0 : Math.round((Math.max(...dates) - Math.min(...dates)) / MS_PER_DAY) + 1;
  const total = flagged.reduce((a, r) => a + r.amount, 0);
  const paid = flagged.flatMap((r) => (r.paid_on === null ? [] : [r.paid_on])).sort();
  const inDays = `in ${fmt.count(days, 'day')}`;
  const title = exhibit.threshold === null
    ? `${fmt.count(n, 'flagged invoice')} ${inDays} from one vendor`
    : `${fmt.count(n, 'invoice')} ${inDays}, ${fmt.word(n, 'just', 'each just')} under the $${fmt.int(exhibit.threshold)} approval limit`;
  const tag = windowTag(exhibit, windows);
  const span = paid.length === 0 ? '' : `, ${fmt.date(paid[0])} to ${fmt.date(paid[paid.length - 1])}`;
  return (
    <article className="exhibit" aria-labelledby="ex-title">
      <div className="ex-head"><span className="ex-tag">Exhibit A</span>{tag !== null && <span className="tag">{tag}</span>}</div>
      <h2 id="ex-title">{title}</h2>
      <p className="ex-who">
        <Button variant="link" onClick={(e) => openCompany(exhibit.company.ticker, e.currentTarget)}>{exhibit.company.name}</Button>
        {` paid ${exhibit.vendor.vendor_name} ${fmt.usd(total)} for them${span}.`}
        <Mark kind="q" source={exhibit.source} />
      </p>
      <Chart rows={rows} threshold={exhibit.threshold} />
      <p className="ex-rule">{exhibit.rule}</p>
    </article>
  );
}

export function Exhibit({ exhibit, note, heatmap, windows, openCompany }: ExhibitProps) {
  if (exhibit) return <Case exhibit={exhibit} windows={windows} openCompany={openCompany} />;
  const top = topTicker(heatmap);
  return (
    <article className="exhibit" aria-labelledby="ex-title">
      <h2 id="ex-title">Exhibit A</h2>
      <p className="ex-who">{note ?? 'This snapshot has no exhibit case to draw.'}</p>
      {top !== null && (
        <Button variant="link" onClick={(e) => openCompany(top, e.currentTarget)}>Open the company with the most flags</Button>
      )}
    </article>
  );
}
