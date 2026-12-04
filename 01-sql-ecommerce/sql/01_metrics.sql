-- =====================================================================
-- 01_metrics.sql : headline business metrics
-- NOTE: the data ends 2011-12-09, so 2011-12 is a partial month and is
-- excluded from every trend and growth figure (flagged, not silently cut).
-- =====================================================================

-- Q0. Cleaning waterfall: how many rows each rule in 00_clean.sql removes.
--   Rules are applied in the same order as 00_clean.sql, so each row is
--   counted once, by the first rule that catches it. The numbers in the
--   README cleaning table come from this query.
WITH dedup AS (
  SELECT DISTINCT * FROM raw_transactions
),
flagged AS (
  SELECT
    invoice, quantity,
    CASE WHEN stock_code IN (SELECT stock_code FROM non_product_codes) THEN 2
         WHEN stock_code LIKE 'gift\_%' ESCAPE '\'                    THEN 3
         WHEN price <= 0                                              THEN 4
         WHEN invoice LIKE 'C%'                                       THEN 6
         WHEN quantity <= 0                                           THEN 5
         ELSE 7 END AS step_no
  FROM dedup
),
steps(step_no, step) AS (
  VALUES (2, 'non-product codes removed'),
         (3, 'gift vouchers removed'),
         (4, 'price <= 0 removed'),
         (5, 'quantity <= 0 on normal invoice removed'),
         (6, 'cancellation lines (to returns)'),
         (7, 'sale lines before entry-error check')
)
SELECT 0 AS step_no, 'raw rows' AS step, COUNT(*) AS lines, NULL AS revenue FROM raw_transactions
UNION ALL
SELECT 1, 'exact duplicates removed',
       (SELECT COUNT(*) FROM raw_transactions) - (SELECT COUNT(*) FROM dedup), NULL
UNION ALL
SELECT s.step_no, s.step, COUNT(f.step_no), NULL
FROM steps s LEFT JOIN flagged f ON f.step_no = s.step_no
GROUP BY s.step_no, s.step
UNION ALL
-- negative quantities on normal invoices all have price 0, so rule 4 already
-- catches them and rule 5 removes nothing extra. Shown so the README can say so.
SELECT 4.1, '  of which: negative quantity on a normal invoice', COUNT(*), NULL
FROM flagged WHERE step_no = 4 AND invoice NOT LIKE 'C%' AND quantity < 0
UNION ALL
SELECT 8, 'order-entry error pairs removed', COUNT(*), ROUND(SUM(revenue), 0) FROM entry_errors
UNION ALL
SELECT 9, 'final sales lines', COUNT(*), ROUND(SUM(revenue), 0) FROM sales
UNION ALL
SELECT 10, 'final returns lines', COUNT(*), ROUND(SUM(revenue_returned), 0) FROM returns
UNION ALL
SELECT 11, 'raw rows with no customer ID', COUNT(*), NULL FROM raw_transactions WHERE customer_id IS NULL
UNION ALL
SELECT 12, 'final sales lines with no customer ID', COUNT(*), ROUND(SUM(revenue), 0) FROM sales WHERE customer_id IS NULL
UNION ALL
SELECT 13, 'final sales lines with customer ID', COUNT(*), ROUND(SUM(revenue), 0) FROM sales WHERE customer_id IS NOT NULL
ORDER BY step_no;

-- Q1. Scale of the business: the numbers that go on slide 1.
SELECT
  COUNT(DISTINCT invoice)                                   AS orders,
  COUNT(DISTINCT customer_id)                               AS identified_customers,
  ROUND(SUM(revenue), 0)                                    AS gross_revenue,
  ROUND((SELECT SUM(revenue_returned) FROM returns), 0)      AS returned_revenue,
  ROUND(SUM(revenue) - (SELECT SUM(revenue_returned) FROM returns), 0) AS net_revenue,
  ROUND(100.0 * (SELECT SUM(revenue_returned) FROM returns) / SUM(revenue), 2) AS return_rate_pct,
  ROUND(SUM(revenue) / COUNT(DISTINCT invoice), 2)          AS avg_order_value,
  MIN(order_date)                                           AS first_day,
  MAX(order_date)                                           AS last_day
FROM sales;

-- Q2. Monthly revenue with MoM and YoY growth.
--   Window functions: LAG over the month series. YoY needs a 12-month lag,
--   which only exists from 2010-12 onward.
WITH monthly AS (
  SELECT order_month,
         ROUND(SUM(revenue), 0)        AS revenue,
         COUNT(DISTINCT invoice)       AS orders,
         COUNT(DISTINCT customer_id)   AS active_customers
  FROM sales
  WHERE order_month < '2011-12'
  GROUP BY order_month
)
SELECT
  order_month,
  revenue,
  orders,
  active_customers,
  ROUND(1.0 * revenue / orders, 2)                                        AS avg_order_value,
  ROUND(100.0 * (revenue - LAG(revenue, 1) OVER w) / LAG(revenue, 1) OVER w, 1)  AS mom_growth_pct,
  ROUND(100.0 * (revenue - LAG(revenue, 12) OVER w) / LAG(revenue, 12) OVER w, 1) AS yoy_growth_pct
FROM monthly
WINDOW w AS (ORDER BY order_month)
ORDER BY order_month;

-- Q3. New vs returning revenue per month.
--   A customer is "new" in the month of their first ever order.
--   Anonymous orders are reported as a third bucket rather than dropped,
--   so the three parts still sum to total revenue.
WITH first_order AS (
  SELECT customer_id, STRFTIME('%Y-%m', MIN(order_date)) AS cohort_month
  FROM orders
  WHERE customer_id IS NOT NULL
  GROUP BY customer_id
)
SELECT
  s.order_month,
  ROUND(SUM(CASE WHEN s.customer_id IS NULL THEN s.revenue ELSE 0 END), 0) AS anonymous_revenue,
  ROUND(SUM(CASE WHEN f.cohort_month = s.order_month THEN s.revenue ELSE 0 END), 0) AS new_revenue,
  ROUND(SUM(CASE WHEN f.cohort_month < s.order_month THEN s.revenue ELSE 0 END), 0) AS returning_revenue,
  ROUND(100.0 * SUM(CASE WHEN f.cohort_month < s.order_month THEN s.revenue ELSE 0 END)
        / NULLIF(SUM(CASE WHEN s.customer_id IS NOT NULL THEN s.revenue ELSE 0 END), 0), 1)
        AS returning_share_of_identified_pct
FROM sales s
LEFT JOIN first_order f ON f.customer_id = s.customer_id
WHERE s.order_month < '2011-12'
GROUP BY s.order_month
ORDER BY s.order_month;

-- Q4. Repeat purchase rate and revenue concentration.
--   Customers grouped by lifetime order count.
WITH buckets AS (
  SELECT
    customer_id,
    orders,
    revenue,
    CASE WHEN orders = 1 THEN '1 order'
         WHEN orders BETWEEN 2 AND 3 THEN '2-3 orders'
         WHEN orders BETWEEN 4 AND 9 THEN '4-9 orders'
         ELSE '10+ orders' END AS order_band
  FROM customers
)
SELECT
  order_band,
  COUNT(*)                                                       AS customers,
  ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM customers), 1)   AS pct_of_customers,
  ROUND(SUM(revenue), 0)                                          AS revenue,
  ROUND(100.0 * SUM(revenue) / (SELECT SUM(revenue) FROM customers), 1) AS pct_of_revenue,
  ROUND(AVG(revenue), 0)                                          AS avg_lifetime_value
FROM buckets
GROUP BY order_band
ORDER BY MIN(orders);

-- Q5. Revenue by country (UK is ~85% of the business; the question is what
--     the other markets are worth per customer).
SELECT
  country,
  COUNT(DISTINCT invoice)                                  AS orders,
  COUNT(DISTINCT customer_id)                              AS customers,
  ROUND(SUM(revenue), 0)                                   AS revenue,
  ROUND(100.0 * SUM(revenue) / (SELECT SUM(revenue) FROM sales), 2) AS pct_of_revenue,
  ROUND(SUM(revenue) / COUNT(DISTINCT invoice), 2)         AS avg_order_value,
  -- only revenue WITH a customer ID, so anonymous sales do not inflate it
  ROUND(SUM(CASE WHEN customer_id IS NOT NULL THEN revenue END)
        / NULLIF(COUNT(DISTINCT customer_id), 0), 0)       AS revenue_per_customer
FROM sales
GROUP BY country
HAVING COUNT(DISTINCT invoice) >= 20
ORDER BY revenue DESC;
