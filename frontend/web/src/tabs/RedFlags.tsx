// The Red flags tab: headline, exhibit, limits, heatmap, reasons and the flag table.
import { useState } from 'react';
import { useApp } from '@/app/context';
import { useCompanyNames, useShape } from '@/app/useShape';
import { SourceNote } from '@/components/SourceNote';
import { monthsBetween } from '@/lib/format';
import { prefersReducedMotion } from '@/lib/motion';
import type { HeatmapRow } from '@/lib/types';
import { Caveats } from './redflags/Caveats';
import { Exhibit } from './redflags/Exhibit';
import { FlagTable } from './redflags/FlagTable';
import type { KindFilter } from './redflags/flagRows';
import { Heatmap } from './redflags/Heatmap';
import { Hero } from './redflags/Hero';
import { Reasons } from './redflags/Reasons';

const TABLE_ID = 'flag-table';

/** Every month from the first invoice to the last, widened to any heatmap month outside that span (an event month
 * is the payment month, which can fall after the last invoice date), so no flagged cell is dropped. */
function heatMonths(first: string, last: string, rows: HeatmapRow[]): string[] {
  let lo = first.slice(0, 7);
  let hi = last.slice(0, 7);
  for (const r of rows) {
    const m = r.month.slice(0, 7);
    if (m < lo) lo = m;
    if (m > hi) hi = m;
  }
  return monthsBetween(lo, hi);
}

export default function RedFlags() {
  const { openCompany } = useApp();
  const summary = useShape('summary');
  const redflags = useShape('redflags');
  const results = useShape('results');
  const names = useCompanyNames();
  const [filter, setFilter] = useState<KindFilter>(null);

  const row = summary?.data.totals.rows[0];
  if (!summary || !redflags || !results) return <p className="note" role="status">Loading the red flags…</p>;
  if (!row) return <p className="note" role="status">This snapshot has no summary row.</p>;

  const red = redflags.data;
  const basis = red.heatmap.month_basis === 'event' ? 'event' : 'invoice';
  const months = heatMonths(row.first_invoice_date, row.last_invoice_date, red.heatmap.rows);
  const pick = (kind: string | null): void => {
    setFilter(filter !== null && filter.kind === kind ? null : { kind });
    document.getElementById(TABLE_ID)?.scrollIntoView({ block: 'start', behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
  };
  return (
    <>
      <SourceNote sourced={summary} />
      <SourceNote sourced={redflags} />
      <SourceNote sourced={results} />
      <Hero summary={row} query={summary.data.totals.query} redflags={red}>
        <Exhibit exhibit={red.exhibit} note={red.exhibit_note} heatmap={red.heatmap.rows} windows={red.windows?.rows} openCompany={openCompany} />
      </Hero>
      <Caveats windows={red.windows} results={results.data} />
      <div className="grid-12">
        <Heatmap
          rows={red.heatmap.rows} query={red.heatmap.query} basis={basis} months={months}
          windows={red.windows ? red.windows.rows : null} names={names} openCompany={openCompany}
        />
        <Reasons panel={red.reasons} picked={filter} onPick={pick} />
        <FlagTable redflags={red} filter={filter} onFilter={setFilter} openCompany={openCompany} />
      </div>
    </>
  );
}
