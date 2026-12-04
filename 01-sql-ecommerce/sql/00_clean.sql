-- =====================================================================
-- 00_clean.sql : raw_transactions  ->  sales / returns / orders / customers
-- Every rule below is a business decision, written down so it can be argued.
-- =====================================================================

-- Codes that are fees, postage, adjustments or tests, not merchandise.
DROP TABLE IF EXISTS non_product_codes;
CREATE TABLE non_product_codes (stock_code TEXT PRIMARY KEY, reason TEXT);
INSERT INTO non_product_codes VALUES
  ('POST', 'postage'), ('DOT', 'postage'), ('C2', 'carriage'),
  ('M', 'manual adjustment'), ('m', 'manual adjustment'),
  ('D', 'discount'), ('S', 'samples'), ('B', 'bad debt adjustment'),
  ('BANK CHARGES', 'fee'), ('AMAZONFEE', 'fee'), ('CRUK', 'commission'),
  ('ADJUST', 'adjustment'), ('ADJUST2', 'adjustment'),
  ('TEST001', 'test'), ('TEST002', 'test');

-- Step 1: exact duplicate rows are system double-writes, keep one copy.
DROP TABLE IF EXISTS stg_dedup;
CREATE TABLE stg_dedup AS
SELECT DISTINCT * FROM raw_transactions;

-- Step 2: merchandise only, positive price.
--   Gift vouchers (gift_0001_*) are excluded: selling a voucher is deferred
--   revenue, not a product sale, and would be double-counted when redeemed.
DROP TABLE IF EXISTS stg_products;
CREATE TABLE stg_products AS
SELECT *
FROM stg_dedup
WHERE stock_code NOT IN (SELECT stock_code FROM non_product_codes)
  AND stock_code NOT LIKE 'gift\_%' ESCAPE '\'
  AND price > 0;

-- Step 3: split sale lines from credit-note lines.
--   Negative quantities on normal invoices are stock write-offs, not sales.
DROP TABLE IF EXISTS stg_sales;
CREATE TABLE stg_sales AS
SELECT ROWID AS line_id, * FROM stg_products
WHERE invoice NOT LIKE 'C%' AND quantity > 0;

DROP TABLE IF EXISTS stg_returns;
CREATE TABLE stg_returns AS
SELECT ROWID AS line_id, * FROM stg_products
WHERE invoice LIKE 'C%';

CREATE INDEX idx_stg_sales_match ON stg_sales(customer_id, stock_code, quantity);

-- Step 4: order-entry errors.
--   A sale that is cancelled in full (same customer, product and quantity)
--   within 24 hours is a typing mistake, not a sale plus a return.
--   Example: invoice 581483, 80,995 units (GBP 168k), cancelled 12 minutes later.
--   Both sides are removed so they inflate neither revenue nor return rate.
--   The match must be ONE-TO-ONE: one credit note cannot cancel two sale
--   lines (C515299 matches two 85-unit lines), so each side is ranked by
--   closeness in time and only the rank-1 pairing is kept.
DROP TABLE IF EXISTS entry_errors;
CREATE TABLE entry_errors AS
WITH candidates AS (
  SELECT s.line_id AS sale_line_id, r.line_id AS return_line_id,
         s.invoice, r.invoice AS cancel_invoice, s.stock_code,
         s.quantity, ROUND(s.quantity * s.price, 2) AS revenue,
         s.invoice_date, r.invoice_date AS cancel_date,
         JULIANDAY(r.invoice_date) - JULIANDAY(s.invoice_date) AS lag_days
  FROM stg_returns r
  JOIN stg_sales s
    ON  s.customer_id = r.customer_id
    AND s.stock_code  = r.stock_code
    AND s.quantity    = -r.quantity
    AND r.invoice_date >= s.invoice_date
    AND JULIANDAY(r.invoice_date) - JULIANDAY(s.invoice_date) <= 1
  -- only large lines: small exact matches are ordinary same-day returns
  WHERE s.quantity * s.price >= 1000
),
ranked AS (
  SELECT *,
         ROW_NUMBER() OVER (PARTITION BY return_line_id ORDER BY lag_days, sale_line_id) AS rn_return,
         ROW_NUMBER() OVER (PARTITION BY sale_line_id   ORDER BY lag_days, return_line_id) AS rn_sale
  FROM candidates
)
SELECT sale_line_id, return_line_id, invoice, cancel_invoice, stock_code,
       quantity, revenue, invoice_date, cancel_date
FROM ranked
WHERE rn_return = 1 AND rn_sale = 1;

-- Step 5a: final sales table.
DROP TABLE IF EXISTS sales;
CREATE TABLE sales AS
SELECT
  invoice,
  stock_code,
  TRIM(description)                    AS description,
  quantity,
  price,
  ROUND(quantity * price, 2)           AS revenue,
  invoice_date,
  DATE(invoice_date)                   AS order_date,
  STRFTIME('%Y-%m', invoice_date)      AS order_month,
  customer_id,
  country
FROM stg_sales
WHERE line_id NOT IN (SELECT sale_line_id FROM entry_errors);

-- Step 5b: returns (credit notes). Kept separate so revenue can be shown
--   gross and net, and return rate can be measured.
DROP TABLE IF EXISTS returns;
CREATE TABLE returns AS
SELECT
  invoice,
  stock_code,
  TRIM(description)                    AS description,
  -quantity                            AS quantity_returned,
  price,
  ROUND(-quantity * price, 2)          AS revenue_returned,
  invoice_date,
  STRFTIME('%Y-%m', invoice_date)      AS return_month,
  customer_id,
  country
FROM stg_returns
WHERE line_id NOT IN (SELECT return_line_id FROM entry_errors);

CREATE INDEX idx_sales_customer ON sales(customer_id);
CREATE INDEX idx_sales_invoice  ON sales(invoice);
CREATE INDEX idx_sales_month    ON sales(order_month);
CREATE INDEX idx_sales_stock    ON sales(stock_code);

-- Order-level table: one row per invoice.
DROP TABLE IF EXISTS orders;
CREATE TABLE orders AS
SELECT
  invoice,
  customer_id,
  country,
  MIN(invoice_date)        AS invoice_date,
  MIN(order_date)          AS order_date,
  MIN(order_month)         AS order_month,
  COUNT(*)                 AS line_items,
  SUM(quantity)            AS units,
  ROUND(SUM(revenue), 2)   AS revenue
FROM sales
GROUP BY invoice, customer_id, country;

CREATE INDEX idx_orders_customer ON orders(customer_id);

-- Customer-level table. Only identified customers: anonymous orders
-- (no customer_id) count toward revenue but cannot be tracked over time.
DROP TABLE IF EXISTS customers;
CREATE TABLE customers AS
SELECT
  customer_id,
  MIN(order_date)                      AS first_order_date,
  STRFTIME('%Y-%m', MIN(order_date))   AS cohort_month,
  MAX(order_date)                      AS last_order_date,
  COUNT(*)                             AS orders,
  ROUND(SUM(revenue), 2)               AS revenue
FROM orders
WHERE customer_id IS NOT NULL
GROUP BY customer_id;

-- Staging tables are not needed after build.
DROP TABLE stg_dedup;
DROP TABLE stg_products;
DROP TABLE stg_sales;
DROP TABLE stg_returns;
