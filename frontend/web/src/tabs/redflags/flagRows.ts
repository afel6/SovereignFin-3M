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

/** A company's flagged invoices: the sum of its heatmap months; null when the heatmap has no row for it. */
export function companyFlagged(red: RedflagsShape, ticker: string): number | null {
  const rows = red.heatmap.rows.filter((r) => r.ticker === ticker);
  return rows.length === 0 ? null : rows.reduce((n, r) => n + r.flagged_count, 0);
}

/** The order the rows are listed in, as the count line words it: "highest score first", "earliest paid date first". */
export function sortPhrase(sort: Sort): string {
  const option = SORT_OPTIONS.find((o) => o.key === sort.key) ?? SORT_OPTIONS[0];
  return `${sort.dir === -1 ? option.high : option.low} ${option.name.toLowerCase()} first`;
}

export interface CountInput {
  listing: Listing;
  filter: KindFilter;
  /** The rows the table shows: the rolling number. */
  shown: number;
  /** Rows of the top-flags panel, and all flagged invoices before its limit. */
  listed: number;
  allTotal: number;
  /** All flagged invoices of the filtered kind, from the reasons panel; null when it lacks the kind. */
  ofKind: number | null;
  /** The chosen company and its flagged invoices (null when unknown); null for all companies. */
  company: { ticker: string; total: number | null } | null;
  sort: Sort;
}

export interface CountParts { before: string; after: string }

const are = (n: number): string => fmt.word(n, 'is', 'are');

/** The count line of one company: against its flagged invoices with no reason filter; with one, among the listed
 * flags of that kind only, since no total of one company's flags of one kind is known. */
function companyParts(c: CountInput, ticker: string, total: number | null, order: string): CountParts {
  if (c.filter !== null) {
    return { before: '', after: ` of the ${fmt.int(c.listing.rows.length)} listed flags of this kind ${are(c.shown)} of ${ticker}${order}` };
  }
  if (total === null) return { before: 'Showing ', after: ` listed ${fmt.word(c.shown, 'flag')} of ${ticker}${order}` };
  return { before: 'Showing ', after: ` of ${fmt.count(total, 'flagged invoice')} of ${ticker}${order}` };
}

/** The count sentence around the rolling number: `${before}${n}${after}`, ending in the order the rows are in. A kind
 * no panel lists is counted among the listed flags and, when the reasons panel has it, against all flagged invoices of
 * that kind. */
export function countParts(c: CountInput): CountParts {
  const order = `, ${sortPhrase(c.sort)}`;
  if (c.company !== null) return companyParts(c, c.company.ticker, c.company.total, order);
  if (c.filter === null) return { before: 'Showing ', after: ` of ${fmt.count(c.allTotal, 'flagged invoice')}${order}` };
  if (c.listing.total !== null) return { before: 'Showing ', after: ` of ${fmt.count(c.listing.total, 'flagged invoice')} of this kind${order}` };
  const inAll = c.ofKind === null ? '' : `, out of ${fmt.count(c.ofKind, 'flagged invoice')} of this kind in all`;
  return { before: '', after: ` of the ${fmt.int(c.listed)} listed flags ${are(c.shown)} of this kind${inAll}${order}` };
}

/** The sentence when every listed score is the same and the rows are sorted by score, so the transaction id alone
 * orders them (as sortRows breaks ties); else null. */
export function tieNote(rows: FlagRow[], sort: Sort): string | null {
  if (sort.key !== 'score' || rows.length < 2 || rows.some((r) => r.score !== rows[0].score)) return null;
  return `All ${rows.length} listed flags tie at score ${fmt.score(rows[0].score)}; ties are ordered by transaction id.`;
}
