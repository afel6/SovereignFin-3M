-- params: ticker, limit, kind (NULL = every kind); min_score (bound by the runner)
-- kind keeps the invoices whose reason kinds hold it.
-- total_rows: flagged invoices that match, counted before the LIMIT
WITH latest AS (
    SELECT model_version
    FROM anomaly_scores
    GROUP BY model_version
    ORDER BY MAX(scored_at) DESC, model_version DESC
    LIMIT 1
)
SELECT a.txn_id,
       c.ticker,
       v.vendor_id,
       v.vendor_name,
       t.invoice_number,
       t.invoice_date,
       t.due_date,
       t.paid_on,
       t.amount,
       a.score,
       a.reasons,
       k.reason_kinds,
       COUNT(*) OVER () AS total_rows
FROM anomaly_scores a
JOIN latest l ON l.model_version = a.model_version
JOIN transactions t ON t.txn_id = a.txn_id
JOIN companies c ON c.company_id = t.company_id
JOIN vendors v ON v.vendor_id = t.vendor_id
CROSS JOIN LATERAL (
    SELECT ARRAY(
        SELECT CASE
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
               END
        FROM unnest(a.reasons) WITH ORDINALITY AS r(reason, ord)
        ORDER BY r.ord
    ) AS reason_kinds
) k
WHERE a.score >= %(min_score)s::real
  AND (%(ticker)s::text IS NULL OR c.ticker = %(ticker)s::text)
  AND (%(kind)s::text IS NULL OR %(kind)s::text = ANY(k.reason_kinds))
ORDER BY a.score DESC, a.txn_id
LIMIT %(limit)s::int
