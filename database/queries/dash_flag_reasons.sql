-- params: min_score (bound by the runner)
-- Flagged invoices of the latest scoring run per reason kind; an invoice counts once per kind.
-- The NULL kind (last) counts flagged invoices whose reasons are empty or hold a NULL entry.
WITH latest AS (
    SELECT model_version
    FROM anomaly_scores
    GROUP BY model_version
    ORDER BY MAX(scored_at) DESC, model_version DESC
    LIMIT 1
),
kinds AS (
    SELECT DISTINCT
           a.txn_id,
           t.amount,
           CASE
               WHEN r.reason ~ '^Amount is [0-9.]+x the median of recent invoices from this vendor$'
                   THEN 'amount_spike'
               WHEN r.reason ~ '^Same amount as an invoice from this vendor [0-9]+ days earlier$'
                   THEN 'duplicate_invoice'
               WHEN r.reason = 'Paid on a weekend'
                   THEN 'weekend_payment'
               WHEN r.reason ~ '^New vendor \(onboarded [0-9]+ days before the invoice\) with an amount at or above the company''s 99th percentile$'
                   THEN 'new_vendor_large'
               WHEN r.reason ~ '^[0-9]+ other invoices from this vendor within [0-9]+ days just under the [0-9,]+ approval threshold$'
                   THEN 'split_payment'
               ELSE r.reason
           END AS reason_kind
    FROM anomaly_scores a
    JOIN latest l ON l.model_version = a.model_version
    JOIN transactions t ON t.txn_id = a.txn_id
    LEFT JOIN LATERAL unnest(a.reasons) AS r(reason) ON true
    WHERE a.score >= %(min_score)s::real
)
SELECT k.reason_kind,
       COUNT(*)      AS invoice_count,
       SUM(k.amount) AS flagged_amount
FROM kinds k
GROUP BY k.reason_kind
ORDER BY k.reason_kind IS NULL, invoice_count DESC, k.reason_kind COLLATE "C"
