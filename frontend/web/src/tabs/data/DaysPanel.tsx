import { useMemo } from 'react';
import { EChart } from '@/components/EChart';
import { NumbersTable } from '@/components/NumbersTable';
import { Panel } from '@/components/Panel';
import { daysLabel, daysOption } from '@/lib/charts';
import { fmt } from '@/lib/format';
import type { DaysRow, Panel as PanelData } from '@/lib/types';
import { useTokens } from './useTokens';

export function DaysPanel({ panel }: { panel: PanelData<DaysRow> }) {
  const tokens = useTokens();
  const rows = useMemo(() => [...panel.rows].sort((a, b) => a.days_from - b.days_from), [panel.rows]);
  const option = useMemo(() => daysOption(rows, tokens), [rows, tokens]);
  const total = rows.reduce((n, r) => n + r.invoice_count, 0);
  const peak = rows.reduce<DaysRow | null>((best, r) => (best === null || r.invoice_count > best.invoice_count ? r : best), null);
  const label = `Days to pay: ${fmt.count(total, 'paid invoice')}${peak ? `; the most common wait is ${daysLabel(peak)} days` : ''}.`;
  return (
    <Panel title="Days to pay" source={panel.query} kind="q" className="span-4">
      <EChart option={option} ariaLabel={label} />
      <p className="note">{fmt.count(total, 'paid invoice')}, counted from invoice date to payment date, in five-day buckets.</p>
      <NumbersTable
        caption="Paid invoices per days-to-pay bucket" columns={['Days to pay', 'Invoices', 'Amount']}
        rows={rows.map((r) => [daysLabel(r), fmt.int(r.invoice_count), fmt.usd(r.total_amount)])}
      />
    </Panel>
  );
}
