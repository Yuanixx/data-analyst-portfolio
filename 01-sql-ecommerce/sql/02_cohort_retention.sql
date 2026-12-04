-- =====================================================================
-- 02_cohort_retention.sql : do customers come back?
-- =====================================================================

-- Q6. Cohort retention matrix.
--   Rows = the month a customer first bought. Columns = months since then.
--   Value = share of that cohort who ordered again in that month.
--   Only cohorts with >= 50 customers are shown, so a 3-customer cohort
--   cannot produce a meaningless "100% retention".
WITH cohort AS (
  SELECT customer_id,
         STRFTIME('%Y-%m', MIN(order_date)) AS cohort_month
  FROM orders
  WHERE customer_id IS NOT NULL
  GROUP BY customer_id
),
cohort_size AS (
  SELECT cohort_month, COUNT(*) AS cohort_customers
  FROM cohort
  GROUP BY cohort_month
  HAVING COUNT(*) >= 50
),
activity AS (
  SELECT DISTINCT
    c.cohort_month,
    o.customer_id,
    -- whole months between the cohort month and the order month
    (CAST(SUBSTR(o.order_month, 1, 4) AS INTEGER) * 12 + CAST(SUBSTR(o.order_month, 6, 2) AS INTEGER))
    - (CAST(SUBSTR(c.cohort_month, 1, 4) AS INTEGER) * 12 + CAST(SUBSTR(c.cohort_month, 6, 2) AS INTEGER))
      AS month_index
  FROM orders o
  JOIN cohort c ON c.customer_id = o.customer_id
  WHERE o.customer_id IS NOT NULL
)
SELECT
  a.cohort_month,
  s.cohort_customers,
  a.month_index,
  COUNT(DISTINCT a.customer_id)                                        AS active_customers,
  ROUND(100.0 * COUNT(DISTINCT a.customer_id) / s.cohort_customers, 1) AS retention_pct
FROM activity a
JOIN cohort_size s ON s.cohort_month = a.cohort_month
GROUP BY a.cohort_month, a.month_index
ORDER BY a.cohort_month, a.month_index;

-- Q7. Time to second order -- how long do we have to win a customer back?
--   Uses LEAD to find each customer's next order date.
--   Two invoices on the same day are one shopping visit, so we work on
--   distinct order DAYS. Otherwise 290 customers would show a "second
--   order" after 0 days that is really the same visit.
WITH order_days AS (
  SELECT DISTINCT customer_id, order_date
  FROM orders
  WHERE customer_id IS NOT NULL
),
ordered AS (
  SELECT customer_id,
         order_date,
         ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY order_date) AS order_seq,
         LEAD(order_date) OVER (PARTITION BY customer_id ORDER BY order_date) AS next_order_date
  FROM order_days
),
gaps AS (
  SELECT CAST(JULIANDAY(next_order_date) - JULIANDAY(order_date) AS INTEGER) AS days_to_next
  FROM ordered
  WHERE order_seq = 1 AND next_order_date IS NOT NULL
)
SELECT
  CASE WHEN days_to_next <= 30  THEN '0-30 days'
       WHEN days_to_next <= 60  THEN '31-60 days'
       WHEN days_to_next <= 90  THEN '61-90 days'
       WHEN days_to_next <= 180 THEN '91-180 days'
       ELSE '180+ days' END AS time_to_second_order,
  COUNT(*)                                                  AS customers,
  ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM gaps), 1)  AS pct_of_repeaters
FROM gaps
GROUP BY time_to_second_order
ORDER BY MIN(days_to_next);

-- Q8. Monthly churn / reactivation flow.
--   Classifies every active customer each month: new, retained (active last
--   month too), or reactivated (active before, but not last month).
--   Lapsed = active last month but NOT this month (the churn side of the flow).
--   retained + lapsed = last month's active customers.
--   2009-12 is the first month of data, so everyone there is "new".
WITH monthly_active AS (
  SELECT DISTINCT customer_id,
         order_month,
         CAST(SUBSTR(order_month, 1, 4) AS INTEGER) * 12 + CAST(SUBSTR(order_month, 6, 2) AS INTEGER) AS m
  FROM orders
  WHERE customer_id IS NOT NULL
),
lapsed AS (
  SELECT p.m + 1 AS m, COUNT(*) AS lapsed_customers
  FROM monthly_active p
  WHERE NOT EXISTS (SELECT 1 FROM monthly_active c
                    WHERE c.customer_id = p.customer_id AND c.m = p.m + 1)
  GROUP BY p.m + 1
),
labelled AS (
  SELECT
    a.customer_id,
    a.order_month,
    a.m,
    CASE
      WHEN NOT EXISTS (SELECT 1 FROM monthly_active p
                       WHERE p.customer_id = a.customer_id AND p.m < a.m) THEN 'new'
      WHEN EXISTS     (SELECT 1 FROM monthly_active p
                       WHERE p.customer_id = a.customer_id AND p.m = a.m - 1) THEN 'retained'
      ELSE 'reactivated'
    END AS status
  FROM monthly_active a
)
SELECT
  l.order_month,
  SUM(l.status = 'new')         AS new_customers,
  SUM(l.status = 'retained')    AS retained_customers,
  SUM(l.status = 'reactivated') AS reactivated_customers,
  COUNT(*)                      AS active_customers,
  MAX(x.lapsed_customers)       AS lapsed_customers,
  ROUND(100.0 * SUM(l.status = 'retained') / COUNT(*), 1) AS retained_share_pct,
  ROUND(100.0 * MAX(x.lapsed_customers)
        / (SUM(l.status = 'retained') + MAX(x.lapsed_customers)), 1) AS lapse_rate_pct
FROM labelled l
LEFT JOIN lapsed x ON x.m = l.m
WHERE l.order_month < '2011-12'
GROUP BY l.order_month
ORDER BY l.order_month;
