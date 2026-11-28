-- params: limit (bound by the runner)
-- total_rows: vendors with at least one invoice, counted before the LIMIT
SELECT v.vendor_id,
       v.vendor_name,
       v.category,
       v.country,
       COUNT(DISTINCT t.company_id) AS company_count,
       COUNT(*)                     AS txn_count,
       SUM(t.amount)                AS total_amount,
       COUNT(*) OVER ()             AS total_rows
FROM transactions t
JOIN vendors v ON v.vendor_id = t.vendor_id
GROUP BY v.vendor_id
ORDER BY total_amount DESC, v.vendor_id
LIMIT %(limit)s::int
