import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { EChart } from '@/components/EChart';
import { NumbersTable } from '@/components/NumbersTable';
import { Panel } from '@/components/Panel';
import { sectorColumns, spendHeight, spendMax, spendOption, spendSeries } from '@/lib/charts';
import { fmt } from '@/lib/format';
import type { Panel as PanelData, SpendRow } from '@/lib/types';
import { useTokens } from './useTokens';

export function SpendPanel({ panel, months }: { panel: PanelData<SpendRow>; months: string[] }) {
  const tokens = useTokens();
  const sectors = useMemo(() => [...new Set(panel.rows.map((r) => r.sector))].sort(), [panel.rows]);
  const series = useMemo(() => spendSeries(panel.rows, sectors, months), [panel.rows, sectors, months]);
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return undefined;
    setWidth(el.clientWidth);
    if (typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const columns = sectorColumns(width);
  const option = useMemo(() => spendOption(series, months, tokens, columns), [series, months, tokens, columns]);
  const max = spendMax(series);
  const label = `Monthly spend for ${fmt.count(sectors.length, 'sector')} on one shared scale from $0 to ${fmt.usdShort(max)}.`;
  const rows = series.flatMap((s) => months.map((m, i) => [s.sector, fmt.month(m), fmt.usd(s.values[i] ?? 0)]));
  return (
    <Panel title="Spend by sector over time" source={panel.query} kind="q" className="span-8">
      <div ref={box}>
        <EChart option={option} ariaLabel={label} height={spendHeight(sectors.length, columns)} />
      </div>
      <p className="note">
        {`${fmt.count(sectors.length, 'sector')} on one vertical scale, from $0 to ${fmt.usdShort(max)} a month, so a taller line means more spend.`}
        Months with no invoices count as $0.
      </p>
      <NumbersTable caption="Spend per sector and invoice month" columns={['Sector', 'Month', 'Spend']} rows={rows} />
    </Panel>
  );
}
