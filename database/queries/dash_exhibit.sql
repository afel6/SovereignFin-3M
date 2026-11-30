-- params: test_start, test_end (the model's test window; a NULL start has no lower bound),
-- window_days; min_score (bound by the runner)
-- The anchor: the latest scoring run's highest-scoring flagged invoice (ties: lowest txn_id) with a
-- split_payment reason and its event date (paid_on, else invoice_date) in the test window.
-- Rows: every invoice of the anchor's company and vendor dated within window_days of the anchor's
-- invoice_date, the anchor included. An invoice without a score in that run has score NULL,
-- flagged false, reasons NULL and reason_kinds empty. No anchor: no rows.
WITH latest AS (
    SELECT model_version
    FROM anomaly_scores
    GROUP BY model_version
    ORDER BY MAX(scored_at) DESC, model_version DESC
    LIMIT 1
),
scores AS NOT MATERIALIZED (
    SELECT a.txn_id,
           a.score,
           a.score >= %(min_score)s::real AS flagged,
           a.reasons,
           ARRAY(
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
           )                              AS reason_kinds
    FROM anomaly_scores a
    JOIN latest l ON l.model_version = a.model_version
),
anchor AS (
    SELECT t.txn_id, t.company_id, t.vendor_id, t.invoice_date
    FROM scores s
    JOIN transactions t ON t.txn_id = s.txn_id
    WHERE s.flagged
      AND 'split_payment' = ANY(s.reason_kinds)
      AND COALESCE(t.paid_on, t.invoice_date) <= %(test_end)s::date
      AND (%(test_start)s::date IS NULL
           OR COALESCE(t.paid_on, t.invoice_date) >= %(test_start)s::date)
    ORDER BY s.score DESC, t.txn_id
    LIMIT 1
)
SELECT t.txn_id = n.txn_id                       AS is_anchor,
       c.ticker,
       c.company_name,
       v.vendor_id,
       v.vendor_name,
       t.txn_id,
       t.invoice_number,
       t.invoice_date,
       t.paid_on,
       t.amount,
       s.score,
       COALESCE(s.flagged, false)                AS flagged,
       s.reasons,
       COALESCE(s.reason_kinds, ARRAY[]::text[]) AS reason_kinds
FROM anchor n
JOIN transactions t
  ON t.company_id = n.company_id
 AND t.vendor_id = n.vendor_id
 AND t.invoice_date BETWEEN n.invoice_date - %(window_days)s::int
                        AND n.invoice_date + %(window_days)s::int
JOIN companies c ON c.company_id = t.company_id
JOIN vendors v ON v.vendor_id = t.vendor_id
LEFT JOIN scores s ON s.txn_id = t.txn_id
ORDER BY t.invoice_date, t.txn_id
