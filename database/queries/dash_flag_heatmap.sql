-- params: min_score (bound by the runner)
-- Flagged invoices of the latest scoring run per (company, event month); only cells with a flag.
-- Event date = paid_on, else invoice_date (the anomaly model's event time).
WITH latest AS (
    SELECT model_version
    FROM anomaly_scores
    GROUP BY model_version
    ORDER BY MAX(scored_at) DESC, model_version DESC
    LIMIT 1
)
SELECT c.ticker,
       date_trunc('month', COALESCE(t.paid_on, t.invoice_date))::date AS month,
       COUNT(*)      AS flagged_count,
       SUM(t.amount) AS flagged_amount
FROM anomaly_scores a
JOIN latest l ON l.model_version = a.model_version
JOIN transactions t ON t.txn_id = a.txn_id
JOIN companies c ON c.company_id = t.company_id
WHERE a.score >= %(min_score)s::real
GROUP BY c.company_id, month
ORDER BY c.ticker COLLATE "C", month
