import { useMemo } from 'react';
import { EChart } from '@/components/EChart';
import { NumbersTable } from '@/components/NumbersTable';
import { fmt } from '@/lib/format';
import { readToken, useThemeVersion } from '@/lib/tokens';
import type { ChartSpec, ChartValue } from '@/lib/types';
import { cellNumber, categoryLabel, chartOption, type ChartTokens } from './chartOption';

const SERIES_TOKENS = ['accent', 'sec-2', 'sec-3', 'sec-4', 'sec-5', 'sec-6', 'sec-7', 'sec-8', 'sec-9'] as const;

function readTokens(): ChartTokens {
  return {
    ink2: readToken('ink-2'),
    ink3: readToken('ink-3'),
    rule: readToken('rule'),
    surface: readToken('surface'),
    series: SERIES_TOKENS.map((n) => readToken(n)),
  };
}

/** A table cell as text: scores to four places, amounts as dollars, other whole numbers grouped, ids as written. */
function cellText(key: string, v: ChartValue | undefined): string {
  if (typeof v !== 'number') return String(v ?? '');
  if (key === 'id' || key.endsWith('_id')) return String(v);
  if (key === 'score') return fmt.score(v);
  if (key.includes('amount')) return fmt.usd(v);
  return Number.isInteger(v) ? fmt.int(v) : String(v);
}

function columnsOf(spec: ChartSpec): string[] {
  const keys: string[] = [];
  for (const row of spec.data) for (const k of Object.keys(row)) if (!keys.includes(k)) keys.push(k);
  return keys;
}

function DataTable({ spec }: { spec: ChartSpec }) {
  const keys = columnsOf(spec);
  return (
    <div className="tbl-wrap">
      <table className="flags">
        <caption className="sr">{spec.title}</caption>
        <thead>
          <tr>{keys.map((k) => <th key={k} scope="col">{k}</th>)}</tr>
        </thead>
        <tbody>
          {spec.data.map((row, i) => (
            <tr key={i}>{keys.map((k) => <td key={k} data-label={k}>{cellText(k, row[k])}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function numbersOf(spec: ChartSpec): (string | number)[][] {
  return spec.data.map((row, i) => [
    categoryLabel(spec, i),
    ...spec.y_fields.map((f) => cellNumber(row[f]) ?? ''),
  ]);
}

/** The chart of an answer: bar, line or pie through ECharts (with its numbers), or a plain table. */
export function AnswerChart({ spec }: { spec: ChartSpec }) {
  const themeVersion = useThemeVersion();
  // The token colours are read again whenever the theme changes.
  const option = useMemo(() => chartOption(spec, readTokens()), [spec, themeVersion]);
  return (
    <div>
      <p className="ag-ct">{spec.title}</p>
      {spec.chart_type === 'table' ? (
        <DataTable spec={spec} />
      ) : (
        <>
          <EChart option={option} ariaLabel={`${spec.title}: ${spec.y_fields.join(', ')} by ${spec.x_field ?? 'row'}`} />
          <NumbersTable caption={spec.title} columns={[spec.x_field ?? 'row', ...spec.y_fields]} rows={numbersOf(spec)} />
        </>
      )}
    </div>
  );
}
