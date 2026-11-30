import { useMemo } from 'react';
import { EChart } from '@/components/EChart';
import { NumbersTable } from '@/components/NumbersTable';
import { Panel } from '@/components/Panel';
import { findClaim } from '@/lib/claims';
import { modelOption, parseInterval, type ModelPoint } from '@/lib/charts';
import { fmt } from '@/lib/format';
import type { ResultsShape } from '@/lib/types';
import { ClaimView } from './ClaimValue';
import { useTokens } from './useTokens';

const SOURCE = 'evaluation/rdl/results.md, Test AUPRC with 95% intervals';
const INTERVALS_TITLE = 'Test AUPRC with 95% intervals';
const ALL_COLUMN = 'all';
const TOP_MODEL = 'B1 GBDT';
const ROW_PX = 34;
const CHROME_PX = 70;
const MODELS = ['B0 rules', 'B0f fair rules', 'B1 GBDT', 'B2 GNN', 'B1b GBDT rule-blind', 'B1r GBDT raw fields', 'B2r GNN raw fields'];
const CLAIM_OF: Record<string, string> = {
  'B0 rules': 'rdl.test.rules.auprc',
  'B1 GBDT': 'rdl.test.gbdt.auprc',
  'B2 GNN': 'rdl.test.gnn.auprc',
};

export function modelPoints(results: ResultsShape): ModelPoint[] {
  const table = results.tables.find((t) => t.title === INTERVALS_TITLE);
  const col = table?.columns.indexOf(ALL_COLUMN) ?? -1;
  return MODELS.flatMap((name) => {
    const cell = col < 0 ? undefined : table?.rows.find((r) => r[0] === name)?.[col];
    return cell === undefined ? [] : [{ name, cell, interval: parseInterval(cell), top: name === TOP_MODEL }];
  });
}

/** Test positives over test targets, from the Setup table; null when the table lacks them. */
export function baseRate(results: ResultsShape): number | null {
  const table = results.tables.find((t) => t.title === 'Setup');
  const row = table?.rows.find((r) => r[0] === 'test');
  const pos = Number(row?.[table?.columns.indexOf('Positives') ?? -1]);
  const targets = Number(row?.[table?.columns.indexOf('Targets') ?? -1]);
  return Number.isFinite(pos) && Number.isFinite(targets) && targets > 0 ? pos / targets : null;
}

function summary(points: ModelPoint[], base: number | null): string {
  const top = points.find((p) => p.top);
  const topText = top ? `; ${top.name} scores ${top.cell}` : '';
  const baseText = base === null ? '' : `; the base rate is ${base.toFixed(3)}`;
  return `Test AUPRC with 95% intervals on a 0 to 1 scale${topText}${baseText}.`;
}

export function ModelPanel({ results }: { results: ResultsShape }) {
  const tokens = useTokens();
  const points = useMemo(() => modelPoints(results), [results]);
  const base = useMemo(() => baseRate(results), [results]);
  const option = useMemo(() => modelOption(points, base, tokens), [points, base, tokens]);
  const checked = points.filter((p) => CLAIM_OF[p.name] !== undefined);
  return (
    <Panel title="Anomaly model comparison" source={SOURCE} kind="f" className="span-6">
      <EChart option={option} ariaLabel={summary(points, base)} height={points.length * ROW_PX + CHROME_PX} />
      <p className="note">
        Each dot is the test-window score (area under the precision-recall curve), each line its 95% interval; the dashed line is the base
        rate{base === null ? '' : ` (${fmt.pct(base, 2)})`}, the share of test invoices that are injected anomalies. {TOP_MODEL}, in blue, is
        the model that scores the invoices.
      </p>
      <p className="note">
        Checked scores:{' '}
        {checked.map((p, i) => {
          const name = CLAIM_OF[p.name] ?? '';
          return <span key={p.name}>{i > 0 ? '; ' : ''}{p.name} <ClaimView claim={findClaim(results, name)} name={name} /></span>;
        })}.
      </p>
      <p className="note">Rows marked rule-blind have the features that restate the injection rules removed; their scores drop sharply.</p>
      <NumbersTable
        caption="Test AUPRC with 95% intervals, all invoice types" columns={['Model', 'Test AUPRC [95% interval]']}
        rows={points.map((p) => [p.name, p.cell])}
      />
    </Panel>
  );
}
