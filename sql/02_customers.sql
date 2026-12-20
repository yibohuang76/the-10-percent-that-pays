-- 02_customers.sql
-- sales_lines -> customers (one row per registered customer, with RFM segment)
-- Guests (no customer ID) can't be tracked over time, so they are left out here.
-- Snapshot date = the day after the last invoice (2011-12-10).

CREATE TEMP TABLE cust_base AS
SELECT
  customer_id,
  min(CASE WHEN line_type = 'Sale' THEN invoice_date END)            AS first_order_date,
  max(CASE WHEN line_type = 'Sale' THEN invoice_date END)            AS last_order_date,
  count(DISTINCT CASE WHEN line_type = 'Sale' THEN invoice END)      AS orders,
  sum(CASE WHEN line_type = 'Sale' THEN revenue ELSE 0 END)          AS gross_revenue,
  -sum(CASE WHEN line_type = 'Return' THEN revenue ELSE 0 END)       AS returned_value,
  sum(revenue)                                                       AS net_revenue
FROM sales_lines
WHERE customer_id IS NOT NULL
GROUP BY customer_id
HAVING count(DISTINCT CASE WHEN line_type = 'Sale' THEN invoice END) > 0;

-- Each customer's main country (where most of their lines were).
CREATE TEMP TABLE cust_country AS
SELECT customer_id, country FROM (
  SELECT customer_id, country,
         row_number() OVER (PARTITION BY customer_id ORDER BY count(*) DESC, country) AS rn
  FROM sales_lines WHERE customer_id IS NOT NULL
  GROUP BY customer_id, country
) x WHERE rn = 1;

-- customer_id breaks ties so the same customer always lands in the same group.
CREATE TEMP TABLE cust_scored AS
SELECT b.*,
  DATE '2011-12-10' - b.last_order_date                              AS recency_days,
  NTILE(5) OVER (ORDER BY DATE '2011-12-10' - b.last_order_date DESC, b.customer_id) AS r_score,
  NTILE(5) OVER (ORDER BY b.orders, b.customer_id)                                  AS f_score,
  NTILE(5) OVER (ORDER BY b.net_revenue, b.customer_id)                             AS m_score
FROM cust_base b;

CREATE TABLE customers AS
SELECT
  s.customer_id,
  c.country,
  CASE WHEN c.country = 'United Kingdom' THEN 'United Kingdom' ELSE 'International' END AS market,
  s.first_order_date,
  s.last_order_date,
  CAST(date_trunc('month', s.first_order_date) AS DATE)              AS cohort_month,
  s.orders,
  CAST(CAST(s.gross_revenue AS NUMERIC(18,2)) AS DOUBLE PRECISION)                                          AS gross_revenue,
  CAST(CAST(s.returned_value AS NUMERIC(18,2)) AS DOUBLE PRECISION)                                         AS returned_value,
  CAST(CAST(s.net_revenue AS NUMERIC(18,2)) AS DOUBLE PRECISION)                                            AS net_revenue,
  CAST(CAST(s.net_revenue / s.orders AS NUMERIC(18,2)) AS DOUBLE PRECISION)                                 AS avg_order_value,
  s.recency_days,
  s.r_score, s.f_score, s.m_score,
  CAST(s.r_score AS TEXT) || CAST(s.f_score AS TEXT) || CAST(s.m_score AS TEXT) AS rfm_code,
  CASE
    WHEN s.r_score >= 4 AND s.f_score >= 4 THEN 'Champions'
    WHEN s.r_score >= 3 AND s.f_score >= 3 THEN 'Loyal'
    WHEN s.r_score >= 4                    THEN 'New / recent'
    WHEN s.r_score <= 2 AND s.f_score >= 3 THEN 'At risk'
    WHEN s.r_score <= 2                    THEN 'Lost / hibernating'
    ELSE 'Needs attention'
  END                                                                AS segment,
  CASE WHEN s.orders = 1 THEN 1 ELSE 0 END                           AS one_time_buyer
FROM cust_scored s
JOIN cust_country c USING (customer_id);
