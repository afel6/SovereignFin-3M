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

/** All flagged invoices of the filtered kind, from the reasons panel; null for all reasons or a kind it lacks. */
export function kindTotal(red: RedflagsShape, filter: KindFilter): number | null {
  if (filter === null) return null;
  return red.reasons.rows.find((r) => r.reason_kind === filter.kind)?.invoice_count ?? null;
}

/** The count sentence around the rolling number: `${before}${n}${after}`. A kind no panel lists is counted among the
 * listed flags and, when the reasons panel has it, against all flagged invoices of that kind. */
export function countParts(l: Listing, filter: KindFilter, listed: number, allTotal: number, ofKind: number | null = null): { before: string; after: string } {
  if (filter === null) return { before: 'Showing ', after: ` of ${fmt.int(allTotal)} flagged invoices, highest score first` };
  if (l.total !== null) return { before: 'Showing ', after: ` of ${fmt.int(l.total)} flagged invoices of this kind` };
  const inAll = ofKind === null ? '' : `, out of ${fmt.int(ofKind)} flagged invoices of this kind in all`;
  return { before: '', after: ` of the ${listed} listed flags are of this kind${inAll}` };
}

/** The sentence when every listed score is the same, else null. */
export function tieNote(rows: FlagRow[]): string | null {
  if (rows.length < 2 || rows.some((r) => r.score !== rows[0].score)) return null;
  return `All ${rows.length} listed flags tie at score ${fmt.score(rows[0].score)}; ties are ordered by transaction id.`;
}
