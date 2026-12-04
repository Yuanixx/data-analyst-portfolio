-- =====================================================================
-- 03_products_rfm.sql : which products and which customers matter
-- =====================================================================

-- Q9. Pareto: what share of products makes 80% of revenue?
WITH product_rev AS (
  SELECT stock_code,
         MAX(description)      AS description,
         SUM(revenue)          AS revenue,
         SUM(quantity)         AS units
  FROM sales
  GROUP BY stock_code
),
ranked AS (
  SELECT *,
         ROW_NUMBER() OVER (ORDER BY revenue DESC)                  AS rnk,
         SUM(revenue) OVER (ORDER BY revenue DESC
                            ROWS UNBOUNDED PRECEDING)                 AS cum_revenue,
         SUM(revenue) OVER ()                                         AS total_revenue,
         COUNT(*)     OVER ()                                         AS total_products
  FROM product_rev
)
SELECT
  MIN(rnk)                                           AS products_for_80pct_revenue,
  MAX(total_products)                                AS total_products,
  ROUND(100.0 * MIN(rnk) / MAX(total_products), 1)   AS pct_of_catalogue
FROM ranked
WHERE cum_revenue >= 0.8 * total_revenue;

-- Q10. Top 15 products by revenue, with return rate.
--   A best-seller with a high return rate is a quality problem, not a win.
WITH product_sales AS (
  SELECT stock_code, MAX(description) AS description,
         SUM(revenue) AS revenue, SUM(quantity) AS units,
         COUNT(DISTINCT customer_id) AS buyers
  FROM sales GROUP BY stock_code
),
product_returns AS (
  SELECT stock_code, SUM(revenue_returned) AS revenue_returned
  FROM returns GROUP BY stock_code
)
SELECT
  p.stock_code,
  p.description,
  ROUND(p.revenue, 0)                                              AS revenue,
  p.units,
  p.buyers,
  ROUND(100.0 * COALESCE(r.revenue_returned, 0) / p.revenue, 1)    AS return_rate_pct
FROM product_sales p
LEFT JOIN product_returns r ON r.stock_code = p.stock_code
ORDER BY p.revenue DESC
LIMIT 15;

-- Q11. Products with the highest return rates (min. GBP 5k sales so the
--      list is not dominated by one-off items).
WITH product_sales AS (
  SELECT stock_code, MAX(description) AS description, SUM(revenue) AS revenue
  FROM sales GROUP BY stock_code
),
product_returns AS (
  SELECT stock_code, SUM(revenue_returned) AS revenue_returned
  FROM returns GROUP BY stock_code
)
SELECT
  p.stock_code,
  p.description,
  ROUND(p.revenue, 0)                                   AS revenue,
  ROUND(r.revenue_returned, 0)                          AS revenue_returned,
  ROUND(100.0 * r.revenue_returned / p.revenue, 1)      AS return_rate_pct
FROM product_sales p
JOIN product_returns r ON r.stock_code = p.stock_code
WHERE p.revenue >= 5000
ORDER BY return_rate_pct DESC
LIMIT 15;

-- Q12. Day-of-week x hour heatmap: when do orders arrive?
--   (Useful for staffing customer service and timing email campaigns.)
SELECT
  CASE STRFTIME('%w', invoice_date)
    WHEN '0' THEN '7 Sun' WHEN '1' THEN '1 Mon' WHEN '2' THEN '2 Tue'
    WHEN '3' THEN '3 Wed' WHEN '4' THEN '4 Thu' WHEN '5' THEN '5 Fri'
    WHEN '6' THEN '6 Sat' END                  AS weekday,
  CAST(STRFTIME('%H', invoice_date) AS INTEGER) AS hour,
  COUNT(*)                                      AS orders,
  ROUND(SUM(revenue), 0)                        AS revenue
FROM orders
GROUP BY weekday, hour
ORDER BY weekday, hour;

-- Q13. RFM segmentation.
--   Recency, Frequency, Monetary each scored 1-5 with NTILE (quintiles).
--   Reference date = the day after the last order in the data.
--   Segment rules follow the common RFM grid; they are a starting point
--   that marketing would tune, not a law. Segments use R and F; M is kept
--   for reference.
--   TIES: NTILE cuts at fixed row counts, so with many equal values it gives
--   identical customers different scores (1,619 one-order customers were
--   split between F=1 and F=2). We give every customer with the same value
--   the lowest tile of that value, so equal behaviour = equal score.
--   Groups are therefore not exactly 20% each.
WITH ref AS (
  SELECT DATE(MAX(order_date), '+1 day') AS ref_date FROM orders
),
rfm AS (
  SELECT
    c.customer_id,
    CAST(JULIANDAY(r.ref_date) - JULIANDAY(c.last_order_date) AS INTEGER) AS recency_days,
    -- how long the customer was actually active (first -> last order).
    -- Needed to turn lifetime revenue into a per-year figure.
    CAST(JULIANDAY(c.last_order_date) - JULIANDAY(c.first_order_date) AS INTEGER) AS active_days,
    c.orders  AS frequency,
    c.revenue AS monetary
  FROM customers c CROSS JOIN ref r
),
tiles AS (
  SELECT *,
         NTILE(5) OVER (ORDER BY recency_days) AS r_tile,
         NTILE(5) OVER (ORDER BY frequency)    AS f_tile,
         NTILE(5) OVER (ORDER BY monetary)     AS m_tile
  FROM rfm
),
scored AS (
  SELECT customer_id, recency_days, active_days, frequency, monetary,
         6 - MIN(r_tile) OVER (PARTITION BY recency_days) AS r_score,  -- recent = 5
         MIN(f_tile) OVER (PARTITION BY frequency)        AS f_score,
         MIN(m_tile) OVER (PARTITION BY monetary)         AS m_score
  FROM tiles
),
segmented AS (
  SELECT *,
    CASE
      WHEN r_score >= 4 AND f_score >= 4                    THEN 'Champions'
      WHEN r_score >= 3 AND f_score >= 3                    THEN 'Loyal'
      WHEN r_score >= 4 AND f_score <= 2                    THEN 'New / Promising'
      WHEN r_score <= 2 AND f_score >= 4                    THEN 'At Risk (high value)'
      WHEN r_score <= 2 AND f_score BETWEEN 2 AND 3         THEN 'Hibernating'
      WHEN r_score <= 2 AND f_score <= 1                    THEN 'Lost'
      ELSE 'Need Attention'
    END AS segment
  FROM scored
)
SELECT
  segment,
  COUNT(*)                                                      AS customers,
  ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM segmented), 1)  AS pct_customers,
  ROUND(SUM(monetary), 0)                                        AS revenue,
  ROUND(100.0 * SUM(monetary) / (SELECT SUM(monetary) FROM segmented), 1) AS pct_revenue,
  ROUND(AVG(recency_days), 0)                                    AS avg_recency_days,
  ROUND(AVG(frequency), 1)                                       AS avg_orders,
  ROUND(AVG(monetary), 0)                                        AS avg_revenue,
  -- avg_revenue is LIFETIME revenue over the ~2 years of data, not per year.
  -- revenue_per_year spreads the segment's revenue over the data window
  -- (first to last day in the data), so it can be used for "per year" claims.
  ROUND(AVG(active_days) / 30.4, 1)                              AS avg_active_months,
  ROUND(SUM(monetary) / ((SELECT JULIANDAY(MAX(order_date)) - JULIANDAY(MIN(order_date)) + 1
                          FROM orders) / 365.0), 0)              AS revenue_per_year
FROM segmented
GROUP BY segment
ORDER BY revenue DESC;
