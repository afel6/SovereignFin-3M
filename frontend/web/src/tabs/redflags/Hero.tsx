// The first screen: the flagged count as the headline, a lead sentence and three key figures.
import type { ReactNode } from 'react';
import { Mark } from '@/components/Mark';
import { fmt, shortUsdParts } from '@/lib/format';
import { reasonLabel } from '@/lib/reasons';
import { DUR_MS, useReducedMotion } from '@/lib/motion';
import type { RedflagsShape, SummaryRow } from '@/lib/types';
import { LateMark, Roll, useRollIn } from './Roll';

const KPI_DELAYS_MS = [DUR_MS.instant, DUR_MS.instant * 2, DUR_MS.instant * 3] as const;

interface KpiProps { label: string; source: string; delayMs: number; sub: string; children: ReactNode }

function Kpi({ label, source, delayMs, sub, children }: KpiProps) {
  return (
    <div>
      <dt>{label}<LateMark delayMs={delayMs}><Mark kind="q" source={source} /></LateMark></dt>
      <dd>{children}<small>{sub}</small></dd>
    </div>
  );
}

function AmountKpi({ row, query, delayMs }: { row: SummaryRow; query: string; delayMs: number }) {
  const parts = shortUsdParts(row.flagged_amount);
  const value = useRollIn(parts.value, delayMs);
  const share = row.total_amount > 0 ? fmt.pct(row.flagged_amount / row.total_amount) : fmt.pct(0);
  return (
    <Kpi
      label="Flagged amount"
      delayMs={delayMs}
      sub={`${share} of ${fmt.usdShort(row.total_amount)} invoiced`}
      source={`${query}: sum of flagged invoice amounts over the sum of all invoice amounts (score >= ${row.min_score})`}
    >
      <Roll value={value} text={fmt.usdShort(row.flagged_amount)} digits={parts.digits} prefix="$" suffix={parts.suffix} />
    </Kpi>
  );
}

function CompaniesKpi({ row, query, delayMs }: { row: SummaryRow; query: string; delayMs: number }) {
  const value = useRollIn(row.flagged_companies, delayMs);
  return (
    <Kpi
      label="Companies with a flag"
      delayMs={delayMs}
      sub="companies in the synthetic ledger"
      source={`${query}: count of companies with at least one flagged invoice (score >= ${row.min_score})`}
    >
      <Roll value={value} text={`${fmt.int(row.flagged_companies)} of ${fmt.int(row.company_count)}`} />
      <span aria-hidden="true"> of {fmt.int(row.company_count)}</span>
    </Kpi>
  );
}

function ReasonKpi({ redflags, delayMs }: { redflags: RedflagsShape; delayMs: number }) {
  const top = redflags.reasons.rows.find((r) => r.reason_kind !== null);
  return (
    <Kpi
      label="Most common reason"
      delayMs={delayMs}
      sub={top ? fmt.count(top.invoice_count, 'flag') : 'no reasons recorded'}
      source={`${redflags.reasons.query}: flagged invoices per reason`}
    >
      {top ? reasonLabel(top.reason_kind) : 'None recorded'}
    </Kpi>
  );
}

export interface HeroProps {
  summary: SummaryRow;
  query: string;
  redflags: RedflagsShape;
  /** The exhibit card, shown beside the headline. */
  children: ReactNode;
}

export function Hero({ summary, query, redflags, children }: HeroProps) {
  const reduced = useReducedMotion();
  const flagged = useRollIn(summary.flagged_count, 0);
  const noReason = redflags.reasons.rows.find((r) => r.reason_kind === null)?.invoice_count ?? 0;
  const named = Math.max(summary.flagged_count - noReason, 0);
  const period = `${fmt.month(summary.first_invoice_date)} to ${fmt.month(summary.last_invoice_date)}`;
  const headline = `${fmt.count(summary.flagged_count, 'invoice')} flagged as possible fraud`;
  const source = `${query}: count of flagged invoices (score >= ${summary.min_score}, model ${summary.model_version})`;
  return (
    <div className="hero">
      <div className="finding">
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' }}>
          <h1>
            <Roll value={flagged} text={headline} animated={!reduced} />
            <span aria-hidden="true"> invoices flagged as possible fraud</span>
          </h1>
          <LateMark delayMs={0}><Mark kind="q" source={source} /></LateMark>
        </div>
        <p className="lead">
          {`Out of ${fmt.count(summary.txn_count, 'invoice')} from ${fmt.count(summary.company_count, 'company', 'companies')}, ${period}. `}
          {`${fmt.int(named)} of the flags ${fmt.word(named, 'names', 'name')} the rule the invoice or its payment broke, so an analyst can check them in seconds.`}
        </p>
        <dl className="kpis">
          <AmountKpi row={summary} query={query} delayMs={KPI_DELAYS_MS[0]} />
          <CompaniesKpi row={summary} query={query} delayMs={KPI_DELAYS_MS[1]} />
          <ReasonKpi redflags={redflags} delayMs={KPI_DELAYS_MS[2]} />
        </dl>
      </div>
      {children}
    </div>
  );
}
