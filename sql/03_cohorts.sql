-- 03_cohorts.sql
-- customers + sales_lines -> cohort_retention (one row per cohort month x months since first order)
-- A customer counts as active in a month if they placed at least one order (sale) that month.
-- Note: the Dec 2009 cohort includes customers who bought before the data starts,
-- so it looks unusually loyal. Read retention from Jan 2010 onward.

CREATE TEMP TABLE active_months AS
SELECT DISTINCT s.customer_id, CAST(date_trunc('month', s.invoice_date) AS DATE) AS active_month
FROM sales_lines s
WHERE s.customer_id IS NOT NULL AND s.line_type = 'Sale';

CREATE TABLE cohort_retention AS
WITH grid AS (
  SELECT c.cohort_month,
         (EXTRACT(YEAR FROM a.active_month) - EXTRACT(YEAR FROM c.cohort_month)) * 12
         + EXTRACT(MONTH FROM a.active_month) - EXTRACT(MONTH FROM c.cohort_month) AS months_since_first,
         count(*) AS active_customers
  FROM active_months a
  JOIN customers c USING (customer_id)
  GROUP BY 1, 2
),
sizes AS (SELECT cohort_month, count(*) AS cohort_size FROM customers GROUP BY 1)
SELECT g.cohort_month,
       to_char(g.cohort_month, 'YYYY-MM')                AS cohort_label,
       CAST(g.months_since_first AS INT)                 AS months_since_first,
       g.active_customers,
       s.cohort_size,
       round(CAST(g.active_customers AS DOUBLE PRECISION) / s.cohort_size, 4) AS retention_rate
FROM grid g JOIN sizes s USING (cohort_month);
