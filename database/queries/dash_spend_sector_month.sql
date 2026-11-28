-- params: none
-- Invoice count and spend per (sector, invoice month); only cells with invoices.
SELECT c.sector,
       date_trunc('month', t.invoice_date)::date AS month,
       COUNT(*)                                  AS txn_count,
       SUM(t.amount)                             AS total_amount
FROM transactions t
JOIN companies c ON c.company_id = t.company_id
GROUP BY c.sector, month
ORDER BY c.sector COLLATE "C", month
