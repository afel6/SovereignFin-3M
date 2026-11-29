import { useMemo } from 'react';
import { EChart } from '@/components/EChart';
import { NumbersTable } from '@/components/NumbersTable';
import { Panel } from '@/components/Panel';
import { treemapOption } from '@/lib/charts';
import { fmt } from '@/lib/format';
import type { Panel as PanelData, VendorRow } from '@/lib/types';
import { useTokens } from './useTokens';

const TREEMAP_HEIGHT = 340;

export function VendorsPanel({ panel }: { panel: PanelData<VendorRow> }) {
  const tokens = useTokens();
  const rows = panel.rows;
  const option = useMemo(() => treemapOption(rows, tokens), [rows, tokens]);
  const total = rows[0]?.total_rows ?? rows.length;
  const first = rows[0];
  const label = first
    ? `Treemap of the ${fmt.count(rows.length, 'vendor')} with the most spend; the largest is ${first.vendor_name} at ${fmt.usdShort(first.total_amount)}.`
    : 'Treemap of vendors by spend; no vendors recorded.';
  return (
    <Panel title="Top vendors by spend" source={panel.query} kind="q" className="span-4">
      <EChart option={option} ariaLabel={label} height={TREEMAP_HEIGHT} />
      <p className="note">{`Top ${fmt.int(rows.length)} of ${fmt.count(total, 'vendor')} by amount.`} Area is spend; hover a block for the category and invoice count.</p>
      <NumbersTable
        caption="Vendors with the most spend" columns={['Vendor', 'Category', 'Country', 'Invoices', 'Spend']}
        rows={rows.map((r) => [r.vendor_name, r.category, r.country, fmt.int(r.txn_count), fmt.usd(r.total_amount)])}
      />
    </Panel>
  );
}
