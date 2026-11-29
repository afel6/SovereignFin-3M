import { Panel } from '@/components/Panel';
import { fmt } from '@/lib/format';
import type { LateRateRow, Panel as PanelData } from '@/lib/types';

/** Rate bins (lower edges) for the warm scale d-b0..d-b4. */
export const LATE_EDGES = [0.02, 0.03, 0.04, 0.05];
/** Invoices of this month on are too recent to be late: 90-day terms plus 15 days of grace pass the data end. */
export const FIRST_INCOMPLETE_MONTH = '2023-09';
const MAX_TERMS_DAYS = 90;
const GRACE_DAYS = 15;
const MONTH_LABEL_EVERY = 6;

const pc0 = (x: number): string => fmt.pct(x, 0);
export const lateBin = (rate: number): number => LATE_EDGES.filter((e) => rate >= e).length;
const LABELS = [
  `under ${pc0(LATE_EDGES[0] ?? 0)}`,
  ...LATE_EDGES.slice(1).map((e, i) => `${pc0(LATE_EDGES[i] ?? 0)} to under ${pc0(e)}`),
  `${pc0(LATE_EDGES[LATE_EDGES.length - 1] ?? 0)} or more`,
];

interface Totals { late: number; paid: number }
const share = (t: Totals): string => (t.paid > 0 ? fmt.pct(t.late / t.paid) : 'none');

function Cell({ row, sector, month }: { row: LateRateRow | undefined; sector: string; month: string }) {
  const inc = month >= FIRST_INCOMPLETE_MONTH;
  const note = inc ? ' (incomplete month)' : '';
  const when = `${sector}, ${fmt.month(month)}`;
  const none = row === undefined || row.paid_count === 0;
  const cls = `c ${none ? 'h0' : `d-b${lateBin(row.late_rate)}`}${inc ? ' d-inc' : ''}`;
  const title = none ? `${when}: no paid invoices${note}`
    : `${when}: ${fmt.int(row.late_count)} of ${fmt.int(row.paid_count)} paid late, ${fmt.pct(row.late_rate)}${note}`;
  return <td className={cls} title={title}><span className="sr">{none ? 'none' : `${fmt.pct(row.late_rate)}${note}`}</span></td>;
}

export function LatePanel({ panel, sectors, months }: { panel: PanelData<LateRateRow>; sectors: string[]; months: string[] }) {
  const byKey = new Map(panel.rows.map((r) => [`${r.sector}|${r.month.slice(0, 7)}`, r]));
  const all = panel.rows.reduce<Totals>((t, r) => ({ late: t.late + r.late_count, paid: t.paid + r.paid_count }), { late: 0, paid: 0 });
  const dataEnd = months[months.length - 1] ?? FIRST_INCOMPLETE_MONTH;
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
            {sectors.map((s) => {
              const complete = months.filter((m) => m < FIRST_INCOMPLETE_MONTH);
              const tot = complete.reduce<Totals>((t, m) => {
                const r = byKey.get(`${s}|${m}`);
                return r ? { late: t.late + r.late_count, paid: t.paid + r.paid_count } : t;
              }, { late: 0, paid: 0 });
              return (
                <tr key={s}>
                  <th scope="row">{s}</th>
                  {months.map((m) => <Cell key={m} row={byKey.get(`${s}|${m}`)} sector={s} month={m} />)}
                  <td className="tot">{share(tot)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="foot">
        <div className="legend">
          Paid late:
          {LABELS.map((l, i) => <span key={l}><i className={`d-b${i}`} />{l}</span>)}
          <span><i className="h0" />no paid invoices</span>
          <span><i className="d-inc" />Incomplete month</span>
        </div>
      </div>
      <p className="note">
        Months from {fmt.month(FIRST_INCOMPLETE_MONTH)} on are hatched and left out of the All column: with payment terms up to {MAX_TERMS_DAYS} days
        plus the {GRACE_DAYS}-day grace, some invoices could not be late by {fmt.date(`${dataEnd}-${lastDay(dataEnd)}`)}, the end of the data.
        Late means paid more than {GRACE_DAYS} days after the due date. Across all months, hatched ones included,
        {' '}{share(all)} of paid invoices ({fmt.int(all.late)} of {fmt.int(all.paid)}) were late.
      </p>
    </Panel>
  );
}

function lastDay(month: string): string {
  const [y, m] = month.split('-').map(Number);
  return String(new Date(Date.UTC(y ?? 1970, m ?? 1, 0)).getUTCDate()).padStart(2, '0');
}
