import { Panel } from '@/components/Panel';
import { fmt } from '@/lib/format';
import type { LateRateRow, Panel as PanelData } from '@/lib/types';

/** Rate bins (lower edges) for the warm scale d-b0..d-b4. */
export const LATE_EDGES = [0.02, 0.03, 0.04, 0.05];
/** The longest payment terms the generator gives an invoice; the snapshot does not carry them. */
const MAX_TERMS_DAYS = 90;
const MS_PER_DAY = 86_400_000;
const MONTH_LABEL_EVERY = 6;

/** The first month with invoices too recent to be late by `dataEnd` ("YYYY-MM-DD"): an invoice dated later than the
 * longest terms plus the grace before the data end could not be paid late within the data. */
export function firstIncompleteMonth(dataEnd: string, graceDays: number): string {
  const cutoff = Date.parse(`${dataEnd}T00:00:00Z`) - (MAX_TERMS_DAYS + graceDays) * MS_PER_DAY;
  return new Date(cutoff).toISOString().slice(0, 7);
}

/** The days after the due date a payment may take before it counts as late: the min_days_late the late-rate query
 * binds, as the snapshot records it; null when it records none. */
function graceOf(params: Record<string, unknown>): number | null {
  const days = params.min_days_late;
  return typeof days === 'number' ? days : null;
}

/** The last day of the latest month the late-rate rows hold ("YYYY-MM-DD"), or null when there are no rows. */
function lateDataEnd(rows: readonly LateRateRow[]): string | null {
  const last = rows.reduce<string | null>((m, r) => (m === null || r.month.slice(0, 7) > m ? r.month.slice(0, 7) : m), null);
  return last === null ? null : `${last}-${lastDay(last)}`;
}

const pc0 = (x: number): string => fmt.pct(x, 0);
export const lateBin = (rate: number): number => LATE_EDGES.filter((e) => rate >= e).length;
const LABELS = [
  `under ${pc0(LATE_EDGES[0] ?? 0)}`,
  ...LATE_EDGES.slice(1).map((e, i) => `${pc0(LATE_EDGES[i] ?? 0)} to under ${pc0(e)}`),
  `${pc0(LATE_EDGES[LATE_EDGES.length - 1] ?? 0)} or more`,
];

interface Totals { late: number; paid: number }
const share = (t: Totals): string => (t.paid > 0 ? fmt.pct(t.late / t.paid) : 'none');

interface CellProps { row: LateRateRow | undefined; sector: string; month: string; inc: boolean }

/** One sector-month: its share is late_count / paid_count, as the All column's is, not the query's rounded late_rate. */
function Cell({ row, sector, month, inc }: CellProps) {
  const note = inc ? ' (incomplete month)' : '';
  const when = `${sector}, ${fmt.month(month)}`;
  if (row === undefined || row.paid_count === 0) {
    return <td className={`c h0${inc ? ' d-inc' : ''}`} title={`${when}: no paid invoices${note}`}><span className="sr">none</span></td>;
  }
  const rate = row.late_count / row.paid_count;
  const title = `${when}: ${fmt.int(row.late_count)} of ${fmt.int(row.paid_count)} paid late, ${fmt.pct(rate)}${note}`;
  return <td className={`c d-b${lateBin(rate)}${inc ? ' d-inc' : ''}`} title={title}><span className="sr">{`${fmt.pct(rate)}${note}`}</span></td>;
}

interface RowProps { sector: string; months: string[]; byKey: Map<string, LateRateRow>; first: string | null }

/** A sector's cells and its All share, which leaves the incomplete months out. */
function SectorRow({ sector, months, byKey, first }: RowProps) {
  const inc = (m: string): boolean => first !== null && m >= first;
  const tot = months.filter((m) => !inc(m)).reduce<Totals>((t, m) => {
    const r = byKey.get(`${sector}|${m}`);
    return r ? { late: t.late + r.late_count, paid: t.paid + r.paid_count } : t;
  }, { late: 0, paid: 0 });
  return (
    <tr>
      <th scope="row">{sector}</th>
      {months.map((m) => <Cell key={m} row={byKey.get(`${sector}|${m}`)} sector={sector} month={m} inc={inc(m)} />)}
      <td className="tot">{share(tot)}</td>
    </tr>
  );
}

interface NoteProps { first: string | null; dataEnd: string | null; grace: number | null; all: Totals }

/** The hatching and the meaning of late, each only when the snapshot records the grace they rest on. */
function Note({ first, dataEnd, grace, all }: NoteProps) {
  const hatched = first !== null && dataEnd !== null && grace !== null;
  return (
    <p className="note">
      {hatched && (
        <>
          Months from {fmt.month(first)} on are hatched and left out of the All column: with payment terms up to {MAX_TERMS_DAYS} days
          plus the {grace}-day grace, some invoices could not be late by {fmt.date(dataEnd)}, the end of the data.{' '}
        </>
      )}
      {grace !== null && <>Late means paid more than {grace} days after the due date. </>}
      Across all months,{hatched ? ' hatched ones included,' : ''}
      {' '}{share(all)} of paid invoices ({fmt.int(all.late)} of {fmt.int(all.paid)}) were late.
    </p>
  );
}

export function LatePanel({ panel, sectors, months }: { panel: PanelData<LateRateRow>; sectors: string[]; months: string[] }) {
  const byKey = new Map(panel.rows.map((r) => [`${r.sector}|${r.month.slice(0, 7)}`, r]));
  const all = panel.rows.reduce<Totals>((t, r) => ({ late: t.late + r.late_count, paid: t.paid + r.paid_count }), { late: 0, paid: 0 });
  const dataEnd = lateDataEnd(panel.rows);
  const grace = graceOf(panel.params);
  const first = dataEnd === null || grace === null ? null : firstIncompleteMonth(dataEnd, grace);
  return (
    <Panel title="Late payment rate by sector and month" source={panel.query} kind="q" className="span-8">
      <div className="heat-scroll">
        <table className="heat d-late" aria-label="Share of paid invoices paid late, by sector and month">
          <thead>
            <tr>
              <td />
              {months.map((m, i) => (
                <th key={m} scope="col" style={{ overflow: 'visible', whiteSpace: 'nowrap' }}>
                  <span className={i % MONTH_LABEL_EVERY === 0 ? undefined : 'sr'}>{fmt.month(m)}</span>
                </th>
              ))}
              <th scope="col" className="tot">All</th>
            </tr>
          </thead>
          <tbody>
            {sectors.map((s) => <SectorRow key={s} sector={s} months={months} byKey={byKey} first={first} />)}
          </tbody>
        </table>
      </div>
      <div className="foot">
        <div className="legend">
          Paid late:
          {LABELS.map((l, i) => <span key={l}><i className={`d-b${i}`} />{l}</span>)}
          <span><i className="h0" />no paid invoices</span>
          {first !== null && <span><i className="d-inc" />Incomplete month</span>}
        </div>
      </div>
      <Note first={first} dataEnd={dataEnd} grace={grace} all={all} />
    </Panel>
  );
}

function lastDay(month: string): string {
  const [y, m] = month.split('-').map(Number);
  return String(new Date(Date.UTC(y ?? 1970, m ?? 1, 0)).getUTCDate()).padStart(2, '0');
}
