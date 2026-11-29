// Flagged invoices per company and month, with the model windows as a band above the months.
import { useState } from 'react';
import { motion } from 'motion/react';
import { Panel } from '@/components/Panel';
import { Button } from '@/components/ui/button';
import { fmt } from '@/lib/format';
import { DUR_MS, STAGGER_MS, useEntrance } from '@/lib/motion';
import type { HeatmapRow, WindowRow } from '@/lib/types';

const TOP_COMPANIES = 20;
const BIN_LABEL = ['0', '1', '2', '3–4', '5–7', '8+'] as const;
const WINDOW_LABEL: Record<WindowRow['window'], string> = {
  train: 'Training window, in-sample', validation: 'Validation', test: 'Held-out test',
};

const MS_PER_S = 1000;
/** The cascade starts with the Red flags sequence's later beats (the headline and exhibit come first). */
const CASCADE_AT_MS = 600;

/** The months appear left to right in time order: one cover over the table slides off to the right (one element,
 * transform only, instead of a fade on every cell). It spans the months' stagger (capped) plus one fade. */
function Cascade({ months }: { months: number }) {
  const ms = Math.min(months * STAGGER_MS.tight, STAGGER_MS.cap) + DUR_MS.fast;
  const [done, setDone] = useState(false);
  if (done) return null;
  return (
    <div className="heat-veil" aria-hidden="true">
      <motion.div
        className="heat-veil-in" initial={{ x: '0%' }} animate={{ x: '100%' }}
        transition={{ duration: ms / MS_PER_S, delay: CASCADE_AT_MS / MS_PER_S, ease: 'linear' }}
        onAnimationComplete={() => setDone(true)}
      />
    </div>
  );
}

function bin(n: number): number {
  if (n <= 2) return Math.max(n, 0);
  if (n <= 4) return 3;
  return n <= 7 ? 4 : 5;
}

interface CompanyLine { ticker: string; total: number; cells: number[] }

/** One line per company with flags: the count for every month (0 where the sparse rows lack it). */
function lines(rows: HeatmapRow[], months: string[]): CompanyLine[] {
  const byTicker = new Map<string, Map<string, number>>();
  const totals = new Map<string, number>();
  for (const r of rows) {
    const m = r.month.slice(0, 7);
    const cells = byTicker.get(r.ticker) ?? new Map<string, number>();
    cells.set(m, (cells.get(m) ?? 0) + r.flagged_count);
    byTicker.set(r.ticker, cells);
    totals.set(r.ticker, (totals.get(r.ticker) ?? 0) + r.flagged_count);
  }
  return [...byTicker.entries()]
    .map(([ticker, cells]) => ({ ticker, total: totals.get(ticker) ?? 0, cells: months.map((m) => cells.get(m) ?? 0) }))
    .sort((a, b) => b.total - a.total || (a.ticker < b.ticker ? -1 : a.ticker > b.ticker ? 1 : 0));
}

interface Segment { key: string; span: number; window: WindowRow['window'] | null }

/** Column groups of the window band: each window over its months, gaps left empty. */
function bandSegments(windows: WindowRow[], months: string[]): Segment[] {
  const out: Segment[] = [];
  let pos = 0;
  // Rows come in model order (train, validation, test); a null start or end is an open bound (the data's first or last month).
  for (const w of windows) {
    const from = w.start === null ? 0 : months.findIndex((m) => m >= w.start!.slice(0, 7));
    const last = w.end === null ? months.length - 1 : months.findLastIndex((m) => m <= w.end!.slice(0, 7));
    const start = Math.max(from, pos);
    if (from < 0 || last < start) continue;
    if (start > pos) out.push({ key: `gap-${pos}`, span: start - pos, window: null });
    out.push({ key: w.window, span: last - start + 1, window: w.window });
    pos = last + 1;
  }
  if (pos < months.length) out.push({ key: 'gap-end', span: months.length - pos, window: null });
  return out;
}

function Head({ months, windows }: { months: string[]; windows: WindowRow[] | null }) {
  const segments = windows ? bandSegments(windows, months) : [];
  return (
    <thead>
      {windows && (
        <tr>
          <td />
          {segments.map((s) =>
            s.window === null
              ? <td key={s.key} colSpan={s.span} />
              : <th key={s.key} colSpan={s.span} scope="colgroup" className={s.window === 'test' ? 'win win-test' : 'win'}>{WINDOW_LABEL[s.window]}</th>)}
          <td />
        </tr>
      )}
      <tr>
        <th scope="col">Ticker</th>
        {months.map((m) => (
          <th key={m} scope="col"><span className="sr">{fmt.month(m)}</span><span aria-hidden="true">{m.endsWith('-01') ? m.slice(0, 4) : ''}</span></th>
        ))}
        <th scope="col" className="tot">Flags</th>
      </tr>
    </thead>
  );
}

export interface HeatmapProps {
  rows: HeatmapRow[];
  query: string;
  basis: 'event' | 'invoice';
  months: string[];
  windows: WindowRow[] | null;
  names: Map<string, string>;
  openCompany: (ticker: string, opener?: HTMLElement | null) => void;
}

export function Heatmap({ rows, query, basis, months, windows, names, openCompany }: HeatmapProps) {
  const [all, setAll] = useState(false);
  const enter = useEntrance();
  const companies = lines(rows, months);
  const shown = all ? companies : companies.slice(0, TOP_COMPANIES);
  return (
    <Panel
      title={`Flagged invoices by company and ${basis} month`}
      source={`${query}: flagged invoices per company and ${basis} month`}
      kind="q"
      className="span-8"
    >
      <div className="heat-scroll">
        {enter && <Cascade months={months.length} />}
        <table className="heat" aria-label={`Flagged invoices per company and ${basis} month`}>
          <Head months={months} windows={basis === 'event' ? windows : null} />
          <tbody>
            {shown.map((c) => (
              <tr key={c.ticker}>
                <th scope="row" title={names.get(c.ticker) ?? c.ticker}>
                  <Button variant="link" onClick={(e) => openCompany(c.ticker, e.currentTarget)}>{c.ticker}</Button>
                </th>
                {c.cells.map((n, i) => (
                  <td key={months[i]} className={`c h${bin(n)}`} title={`${c.ticker}, ${fmt.month(months[i])}: ${n} flagged`}>
                    <span className="sr">{n}</span>
                  </td>
                ))}
                <td className="tot">{fmt.int(c.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="foot">
        <div className="legend">
          Flags per month:
          {BIN_LABEL.map((l, i) => <span key={l}><i className={`h${i}`} />{l}</span>)}
        </div>
        {companies.length > TOP_COMPANIES && (
          <Button aria-expanded={all} onClick={() => setAll(!all)}>
            {all ? 'Show the top 20' : `Show all ${companies.length} companies`}
          </Button>
        )}
      </div>
    </Panel>
  );
}
