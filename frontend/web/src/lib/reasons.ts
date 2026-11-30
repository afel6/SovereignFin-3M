// Plain-language names of the anomaly reason kinds (data-layer.md "Dashboard queries": reason_kind).
import type { ReasonKind } from './types';

export const REASON_KINDS: readonly ReasonKind[] = [
  'weekend_payment', 'amount_spike', 'duplicate_invoice', 'split_payment', 'new_vendor_large',
];

const LABEL: Record<ReasonKind, string> = {
  weekend_payment: 'Paid on a weekend',
  amount_spike: 'Far above the vendor median',
  duplicate_invoice: 'Same amount as a recent invoice',
  split_payment: 'Split just under the approval limit',
  new_vendor_large: 'Large first invoice, new vendor',
};

export const NO_REASON_LABEL = 'No rule reason (model score only)';

export function isReasonKind(kind: string | null): kind is ReasonKind {
  return kind !== null && (REASON_KINDS as readonly string[]).includes(kind);
}

/** A known kind's label; null is the no-reason group; any other kind is a stored text, shown as it is. */
export function reasonLabel(kind: string | null): string {
  if (kind === null) return NO_REASON_LABEL;
  return isReasonKind(kind) ? LABEL[kind] : kind;
}
