-- Monthly leading indicators: one row per full month.
-- Revenue is the result; these move first: who is buying, who is new, who comes back, who has gone quiet.
-- Customer measures count registered customers with at least one sale line (guests have no ID).

-- Months before end_month are complete (the data ends 9 Dec 2011, so Dec 2011 is left out).
-- start_month: the first month of data. In it every customer looks new, and nobody can have gone
-- 90 days quiet until three months in, so those cells are left empty rather than shown as real readings.
CREATE TEMP TABLE ind_bounds AS
SELECT CAST(date_trunc('month', max(invoice_date) + 1) AS DATE) AS end_month,
       CAST(date_trunc('month', min(invoice_date)) AS DATE) AS start_month
FROM sales_lines;

CREATE TEMP TABLE ind_sales AS
SELECT CAST(date_trunc('month', invoice_date) AS DATE) AS month,
       sum(revenue) AS net_revenue,
       sum(CASE WHEN line_type = 'Sale' THEN revenue ELSE 0 END) AS gross_sales,
       -sum(CASE WHEN line_type = 'Return' THEN revenue ELSE 0 END) AS returns_value,
       count(DISTINCT CASE WHEN line_type = 'Sale' THEN invoice END) AS orders
FROM sales_lines
GROUP BY 1;

-- Each registered customer's buying months, and the month of their first order.
CREATE TEMP TABLE ind_active AS
SELECT DISTINCT customer_id, CAST(date_trunc('month', invoice_date) AS DATE) AS month
FROM sales_lines
WHERE line_type = 'Sale' AND customer_id IS NOT NULL;

CREATE TEMP TABLE ind_first AS
SELECT customer_id, min(month) AS first_month
FROM ind_active
GROUP BY customer_id;

CREATE TEMP TABLE ind_cust AS
SELECT a.month,
       count(*) AS active_customers,
       sum(CASE WHEN f.first_month = a.month THEN 1 ELSE 0 END) AS new_customers
FROM ind_active a
JOIN ind_first f ON f.customer_id = a.customer_id
GROUP BY a.month;

-- Month-1 retention, dated to the month it is measured in:
-- of last month's new customers, the share who ordered again this month.
CREATE TEMP TABLE ind_m1 AS
SELECT CAST(f.first_month + INTERVAL '1 month' AS DATE) AS month,
       count(*) AS prev_new_customers,
       count(a.customer_id) AS prev_new_returned
FROM ind_first f
LEFT JOIN ind_active a
       ON a.customer_id = f.customer_id
      AND a.month = CAST(f.first_month + INTERVAL '1 month' AS DATE)
GROUP BY 1;

-- Customers gone quiet: dated to the day a customer reached 90 days without an order.
CREATE TEMP TABLE ind_days AS
SELECT DISTINCT customer_id, invoice_date AS d
FROM sales_lines
WHERE line_type = 'Sale' AND customer_id IS NOT NULL;

CREATE TEMP TABLE ind_lapse AS
SELECT CAST(date_trunc('month', x.d + 90) AS DATE) AS month, count(*) AS lapsed_customers
FROM (SELECT customer_id, d, lead(d) OVER (PARTITION BY customer_id ORDER BY d) AS next_d
      FROM ind_days) x
WHERE x.next_d IS NULL OR x.next_d > x.d + 90
GROUP BY 1;

CREATE TABLE monthly_indicators AS
SELECT s.month,
       to_char(s.month, 'YYYY-MM') AS month_label,
       s.net_revenue,
       s.gross_sales,
       s.orders,
       s.gross_sales / NULLIF(s.orders, 0) AS avg_order_value,
       s.returns_value / NULLIF(s.gross_sales, 0) AS return_rate,
       c.active_customers,
       CASE WHEN s.month > b.start_month THEN c.new_customers END AS new_customers,
       CASE WHEN s.month > b.start_month THEN c.active_customers - c.new_customers END AS returning_customers,
       CAST(m.prev_new_returned AS DOUBLE PRECISION) / NULLIF(m.prev_new_customers, 0) AS m1_retention,
       CASE WHEN s.month >= CAST(b.start_month + INTERVAL '3 months' AS DATE)
            THEN coalesce(l.lapsed_customers, 0) END AS lapsed_customers
FROM ind_sales s
CROSS JOIN ind_bounds b
LEFT JOIN ind_cust c ON c.month = s.month
LEFT JOIN ind_m1 m ON m.month = s.month
LEFT JOIN ind_lapse l ON l.month = s.month
WHERE s.month < b.end_month
ORDER BY s.month;
