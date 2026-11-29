// Which flags the table lists, in which order, and what its count line says.
import { fmt } from '@/lib/format';
import { isReasonKind } from '@/lib/reasons';
import type { FlagRow, RedflagsShape } from '@/lib/types';

/** null = all reasons; otherwise the picked reason kind (null kind = no rule reason). */
export type KindFilter = { kind: string | null } | null;

export type SortKey = 'score' | 'amount' | 'invoice_date' | 'paid_on';
export interface Sort { key: SortKey; dir: 1 | -1 }

export const SORT_OPTIONS: { key: SortKey; name: string; high: string; low: string }[] = [
  { key: 'score', name: 'Score', high: 'highest', low: 'lowest' },
  { key: 'amount', name: 'Amount', high: 'highest', low: 'lowest' },
  { key: 'invoice_date', name: 'Invoice date', high: 'latest', low: 'earliest' },
  { key: 'paid_on', name: 'Paid date', high: 'latest', low: 'earliest' },
];

export interface Listing { rows: FlagRow[]; total: number | null }

/** The rows for a reason filter: the per-kind panel when the snapshot has one, else the top flags that carry the kind. */
export function listing(red: RedflagsShape, filter: KindFilter): Listing {
  if (filter === null) return { rows: red.top_flags.rows, total: null };
  const { kind } = filter;
  const panel = kind !== null && isReasonKind(kind) ? red.top_by_kind?.[kind] : undefined;
  if (panel) return { rows: panel.rows, total: panel.rows[0]?.total_rows ?? 0 };
  const rows = red.top_flags.rows.filter((r) => (kind === null ? r.reason_kinds.length === 0 : r.reason_kinds.includes(kind)));
  return { rows, total: null };
}

function value(r: FlagRow, key: SortKey): number | string {
  const v = r[key];
  return v ?? '';
}

export function sortRows(rows: FlagRow[], sort: Sort): FlagRow[] {
  return [...rows].sort((a, b) => {
    const x = value(a, sort.key);
    const y = value(b, sort.key);
    if (x !== y) return (x > y ? 1 : -1) * sort.dir;
    return a.txn_id - b.txn_id;
  });
}

/** The count sentence around the rolling number: `${before}${n}${after}`. */
export function countParts(l: Listing, filter: KindFilter, listed: number, allTotal: number): { before: string; after: string } {
  if (filter === null) return { before: 'Showing ', after: ` of ${fmt.int(allTotal)} flagged invoices, highest score first` };
  if (l.total !== null) return { before: 'Showing ', after: ` of ${fmt.int(l.total)} flagged invoices of this kind` };
  return { before: '', after: ` of the ${listed} listed flags` };
}

/** The sentence when every listed score is the same, else null. */
export function tieNote(rows: FlagRow[]): string | null {
  if (rows.length < 2 || rows.some((r) => r.score !== rows[0].score)) return null;
  return `All ${rows.length} listed flags tie at score ${fmt.score(rows[0].score)}; ties are ordered by transaction id.`;
}
