-- params: bucket_days (bound by the runner)
-- Paid invoices per bucket of days from invoice to payment; days_from and days_to are inclusive.
SELECT b.days_from,
       b.days_from + %(bucket_days)s::int - 1 AS days_to,
       COUNT(*)                               AS invoice_count,
       SUM(b.amount)                          AS total_amount
FROM (
    SELECT floor((t.paid_on - t.invoice_date)::numeric / %(bucket_days)s::int)::int
               * %(bucket_days)s::int AS days_from,
           t.amount
    FROM transactions t
    WHERE t.paid_on IS NOT NULL
) b
GROUP BY b.days_from
ORDER BY b.days_from
