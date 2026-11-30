-- params: train_start, train_end, validation_start, validation_end, test_start, test_end
-- (a NULL start has no lower bound); min_score (bound by the runner)
-- Scored invoices of the latest scoring run, and the flagged ones, per model window by event date
-- (paid_on, else invoice_date; bounds inclusive). A last row (window NULL) counts the scored
-- invoices in no window; it is there only when there are any.
WITH latest AS (
    SELECT model_version
    FROM anomaly_scores
    GROUP BY model_version
    ORDER BY MAX(scored_at) DESC, model_version DESC
    LIMIT 1
),
scored AS (
    SELECT COALESCE(t.paid_on, t.invoice_date) AS event_date,
           a.score >= %(min_score)s::real      AS flagged
    FROM anomaly_scores a
    JOIN latest l ON l.model_version = a.model_version
    JOIN transactions t ON t.txn_id = a.txn_id
),
windows (ord, name, start_date, end_date) AS (
    VALUES (1, 'train', %(train_start)s::date, %(train_end)s::date),
           (2, 'validation', %(validation_start)s::date, %(validation_end)s::date),
           (3, 'test', %(test_start)s::date, %(test_end)s::date)
),
per_window AS (
    SELECT w.ord,
           w.name,
           w.start_date,
           w.end_date,
           COUNT(s.event_date)               AS invoices,
           COUNT(*) FILTER (WHERE s.flagged) AS flagged
    FROM windows w
    LEFT JOIN scored s
      ON s.event_date <= w.end_date
     AND (w.start_date IS NULL OR s.event_date >= w.start_date)
    GROUP BY w.ord, w.name, w.start_date, w.end_date
),
outside AS (
    SELECT 4                                 AS ord,
           NULL::text                        AS name,
           NULL::date                        AS start_date,
           NULL::date                        AS end_date,
           COUNT(*)                          AS invoices,
           COUNT(*) FILTER (WHERE s.flagged) AS flagged
    FROM scored s
    WHERE NOT EXISTS (
        SELECT 1
        FROM windows w
        WHERE s.event_date <= w.end_date
          AND (w.start_date IS NULL OR s.event_date >= w.start_date)
    )
    HAVING COUNT(*) > 0
)
SELECT name       AS "window",
       start_date AS "start",
       end_date   AS "end",
       invoices,
       flagged
FROM (
    SELECT * FROM per_window
    UNION ALL
    SELECT * FROM outside
) AS counted
ORDER BY ord
