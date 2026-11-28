-- params: ticker; min_score, min_days_late (bound by the runner)
-- One company: spend, late payments and flagged invoices of the latest scoring run.
WITH latest AS (
    SELECT model_version
    FROM anomaly_scores
    GROUP BY model_version
    ORDER BY MAX(scored_at) DESC, model_version DESC
    LIMIT 1
),
flagged AS (
    SELECT a.txn_id
    FROM anomaly_scores a
    JOIN latest l ON l.model_version = a.model_version
    WHERE a.score >= %(min_score)s::real
)
SELECT c.ticker,
       c.company_name,
       c.sector,
       c.size_tier,
       COUNT(DISTINCT t.vendor_id)                                          AS vendor_count,
       COUNT(t.txn_id)                                                      AS txn_count,
       COALESCE(SUM(t.amount), 0)                                           AS total_amount,
       COUNT(t.txn_id) FILTER (WHERE t.paid_on IS NULL)                     AS unpaid_count,
       ROUND(AVG(t.paid_on - t.invoice_date), 2)                            AS avg_days_to_pay,
       COUNT(t.txn_id) FILTER (WHERE t.paid_on - t.due_date > %(min_days_late)s) AS late_count,
       COALESCE(SUM(t.amount) FILTER (WHERE t.paid_on - t.due_date > %(min_days_late)s), 0)
                                                                            AS late_amount,
       COUNT(f.txn_id)                                                      AS flagged_count,
       COALESCE(SUM(t.amount) FILTER (WHERE f.txn_id IS NOT NULL), 0)       AS flagged_amount,
       MIN(t.invoice_date)                                                  AS first_invoice_date,
       MAX(t.invoice_date)                                                  AS last_invoice_date
FROM companies c
LEFT JOIN transactions t ON t.company_id = c.company_id
LEFT JOIN flagged f ON f.txn_id = t.txn_id
WHERE c.ticker = %(ticker)s::text
GROUP BY c.company_id
