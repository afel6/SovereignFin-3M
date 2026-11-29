import { useMemo } from 'react';
import { useShape } from '@/app/useShape';
import { SourceNote } from '@/components/SourceNote';
import { monthsBetween } from '@/lib/format';
import { DaysPanel } from './data/DaysPanel';
import { LatePanel } from './data/LatePanel';
import { ModelPanel } from './data/ModelPanel';
import { QaPanel } from './data/QaPanel';
import { SpendPanel } from './data/SpendPanel';
import { VendorsPanel } from './data/VendorsPanel';

export default function Data() {
  const data = useShape('data');
  const results = useShape('results');
  const summary = useShape('summary');
  const total = summary?.data.totals.rows[0];
  const months = useMemo(
    () => (total ? monthsBetween(total.first_invoice_date, total.last_invoice_date) : []),
    [total],
  );
  const sectors = useMemo(
    () => [...new Set((data?.data.late_rate.rows ?? []).map((r) => r.sector))].sort(),
    [data],
  );
  if (!data || !results || !summary) return <p role="status">Loading the data panels.</p>;
  if (!total) return <p role="status">The recorded summary has no rows, so the month range is unknown.</p>;
  const d = data.data;
  return (
    <>
      <SourceNote sourced={data} />
      <div className="grid-12">
        <SpendPanel panel={d.spend_sector_month} months={months} />
        <DaysPanel panel={d.days_to_pay} />
        <LatePanel panel={d.late_rate} sectors={sectors} months={months} />
        <VendorsPanel panel={d.top_vendors} />
        <ModelPanel results={results.data} />
        <QaPanel results={results.data} />
      </div>
    </>
  );
}
