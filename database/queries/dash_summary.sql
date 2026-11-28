-- params: min_score (bound by the runner)
-- One row: spend totals and the flagged invoices of the latest scoring run.
WITH latest AS (
    SELECT model_version
    FROM anomaly_scores
    GROUP BY model_version
    ORDER BY MAX(scored_at) DESC, model_version DESC
    LIMIT 1
),
flags AS (
    SELECT COUNT(*)                                                    AS scored_count,
           COUNT(*) FILTER (WHERE a.score >= %(min_score)s::real)      AS flagged_count,
           COALESCE(SUM(t.amount) FILTER (WHERE a.score >= %(min_score)s::real), 0)
                                                                       AS flagged_amount,
           COUNT(DISTINCT t.company_id) FILTER (WHERE a.score >= %(min_score)s::real)
                                                                       AS flagged_companies
    FROM anomaly_scores a
    JOIN latest l ON l.model_version = a.model_version
    JOIN transactions t ON t.txn_id = a.txn_id
),
spend AS (
    SELECT COUNT(*)                     AS txn_count,
           COALESCE(SUM(t.amount), 0)   AS total_amount,
           MIN(t.invoice_date)          AS first_invoice_date,
           MAX(t.invoice_date)          AS last_invoice_date
    FROM transactions t
)
SELECT (SELECT model_version FROM latest)    AS model_version,
       f.scored_count,
       f.flagged_count,
       f.flagged_amount,
       f.flagged_companies,
       (SELECT COUNT(*) FROM companies)      AS company_count,
       s.txn_count,
       s.total_amount,
       s.first_invoice_date,
       s.last_invoice_date,
       %(min_score)s::real                   AS min_score
FROM flags f
CROSS JOIN spend s
