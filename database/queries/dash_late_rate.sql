-- params: min_days_late (bound by the runner)
-- Late share of paid invoices per (sector, invoice month); unpaid invoices are never late.
SELECT c.sector,
       date_trunc('month', t.invoice_date)::date AS month,
       COUNT(*)                                  AS invoice_count,
       COUNT(t.paid_on)                          AS paid_count,
       COUNT(*) FILTER (WHERE t.paid_on - t.due_date > %(min_days_late)s) AS late_count,
       ROUND(
           COUNT(*) FILTER (WHERE t.paid_on - t.due_date > %(min_days_late)s)::numeric
               / NULLIF(COUNT(t.paid_on), 0),
           4
       )                                         AS late_rate
FROM transactions t
JOIN companies c ON c.company_id = t.company_id
GROUP BY c.sector, month
ORDER BY c.sector COLLATE "C", month
