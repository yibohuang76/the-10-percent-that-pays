-- 01_clean_lines.sql
-- raw (1,067,371 rows, both Excel sheets stacked) -> lines_classified -> sales_lines
-- Every raw row gets exactly one line_class, so the cleaning log can account for all of them.

-- 1. Drop exact duplicates. The two sheets overlap and some lines were entered twice.
CREATE TEMP TABLE dedup AS
SELECT DISTINCT invoice, trim(stock_code) AS stock_code, trim(description) AS description,
       quantity, invoice_date, price, CAST(customer_id AS BIGINT) AS customer_id, country
FROM raw;

-- 2. Classify every remaining line.
CREATE TEMP TABLE lines_classified AS
SELECT d.*,
  CASE
    WHEN invoice LIKE 'A%'                                          THEN 'Bad-debt adjustment'
    WHEN upper(stock_code) IN ('POST','DOT','C2')                   THEN 'Postage / carriage'
    WHEN upper(stock_code) IN ('M','D','S','B','BANK CHARGES','AMAZONFEE','CRUK','PADS')
      OR upper(stock_code) LIKE 'ADJUST%' OR upper(stock_code) LIKE 'TEST%'
      OR stock_code LIKE 'gift\_%'                                  THEN 'Fees, manual & test codes'
    WHEN invoice LIKE 'C%'                                          THEN 'Return'
    WHEN quantity <= 0                                              THEN 'Stock write-off'
    WHEN price <= 0                                                 THEN 'Zero-price line'
    ELSE 'Sale'
  END AS line_class
FROM dedup d;

-- 3. One description per product: the most common wording on real sales, in title case.
CREATE TEMP TABLE product_names AS
SELECT stock_code, description FROM (
  SELECT stock_code, replace(initcap(upper(description)), '''S', '''s') AS description,
         row_number() OVER (PARTITION BY stock_code ORDER BY count(*) DESC, upper(description)) AS rn
  FROM lines_classified
  WHERE line_class = 'Sale' AND description IS NOT NULL
  GROUP BY stock_code, upper(description)
) x WHERE rn = 1;

-- 4. Analysis table: product sales and returns only.
CREATE TEMP TABLE sales_base AS
SELECT
  l.invoice,
  CAST(l.invoice_date AS DATE)                        AS invoice_date,
  l.invoice_date                                      AS invoice_datetime,
  CAST(EXTRACT(HOUR FROM l.invoice_date) AS INT)      AS invoice_hour,
  l.stock_code,
  COALESCE(p.description, initcap(l.description), '(no description)') AS product,
  l.line_class                                        AS line_type,
  l.quantity,
  -- Prices in the source are British pounds. Converted to US dollars at one fixed rate:
  -- $1.58 per GBP 1, roughly the average of the 2010 and 2011 yearly rates.
  CAST(CAST(l.price * 1.58 AS NUMERIC(18,4)) AS DOUBLE PRECISION)            AS unit_price,
  CAST(CAST(l.quantity * l.price * 1.58 AS NUMERIC(18,2)) AS DOUBLE PRECISION) AS revenue,
  l.customer_id,
  CASE WHEN l.customer_id IS NULL THEN 'Guest (no ID)' ELSE 'Registered' END AS customer_type,
  CASE l.country
    WHEN 'EIRE' THEN 'Ireland'
    WHEN 'RSA'  THEN 'South Africa'
    WHEN 'USA'  THEN 'United States'
    WHEN 'Korea' THEN 'South Korea'
    WHEN 'European Community' THEN 'Unspecified'
    ELSE l.country
  END                                                 AS country,
  CASE WHEN l.country = 'United Kingdom' THEN 'United Kingdom' ELSE 'International' END AS market
FROM lines_classified l
LEFT JOIN product_names p USING (stock_code)
WHERE l.line_class IN ('Sale', 'Return');

-- Rank products (all markets) and non-UK countries by net revenue, for the Top-N charts.
CREATE TEMP TABLE product_ranks AS
SELECT product, CAST(rank() OVER (ORDER BY sum(revenue) DESC) AS INT) AS product_rank
FROM sales_base GROUP BY product;

CREATE TEMP TABLE country_ranks AS
SELECT country, CAST(rank() OVER (ORDER BY sum(revenue) DESC) AS INT) AS intl_country_rank
FROM sales_base WHERE market = 'International' GROUP BY country;

CREATE TABLE sales_lines AS
SELECT b.*, p.product_rank, c.intl_country_rank
FROM sales_base b
JOIN product_ranks p ON p.product = b.product
LEFT JOIN country_ranks c ON c.country = b.country;

-- 5. Cleaning log: where every raw row went.
CREATE TABLE cleaning_log AS
SELECT 'Raw rows (both sheets)' AS step, CAST(count(*) AS BIGINT) AS rows_affected, 0 AS step_order, 'Input' AS action FROM raw
UNION ALL SELECT 'Exact duplicate rows', (SELECT count(*) FROM raw) - (SELECT count(*) FROM dedup), 1, 'Removed'
UNION ALL SELECT line_class, count(*),
       CASE line_class WHEN 'Sale' THEN 9 WHEN 'Return' THEN 8 ELSE 2 END,
       CASE WHEN line_class IN ('Sale','Return') THEN 'Kept' ELSE 'Removed' END
FROM lines_classified GROUP BY line_class;
