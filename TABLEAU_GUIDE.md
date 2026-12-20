# The 10% That Pays: online retail dashboard in Tableau

Data: UCI *Online Retail II*, a UK online gift wholesaler, Dec 2009 – Dec 2011 (CC BY 4.0, public dataset).
Pipeline: Python reads the Excel file, and SQL (in Tableau's own Hyper engine) does all the cleaning.

> **Currency:** the source prices are British pounds. `sql/01_clean_lines.sql` converts them to US dollars at one fixed rate, **$1.58 per £1** (roughly the 2010–2011 average), so every output table and the dashboard are in USD. Net revenue = **$29.9M**. Sections below that quote £ figures predate the conversion: multiply by 1.58. To change the rate, edit the `1.58` in that file and rerun both scripts.

## Quick start: the workbook is already built

Open **`The 10% That Pays.twbx`** in Tableau Public. It has a headline title, a Market filter, five headline numbers, the monthly revenue trend, the cohort retention heatmap, customer segments, top products, top markets outside the UK, a "where the rows went" cleaning chart and an About box. Publish with **File → Save to Tableau Public As…**.

To rebuild everything from the raw file:

```powershell
python -I clean_retail.py "C:\path\to\online_retail_II.xlsx"
```

```powershell
python -I build_workbook.py
```

The title text is fixed in `build_workbook.py` (`TITLE`, `SUBTITLE`, `ABOUT`), so update it there if the numbers change. Sections 3–6 below explain how each chart was made, in case you want to rebuild or change one by hand.

## Rebuild the data

```powershell
python -I clean_retail.py "C:\path\to\online_retail_II.xlsx"
```

(Use the extracted `.xlsx`, not the `.zip`. With no argument it uses `raw\online_retail_II.xlsx`.) The first run converts the Excel file to CSV, which takes about a minute. After that it's cached and a rebuild takes about 20 seconds.

| File | One row per | Use it for |
|---|---|---|
| `tableau_build/sales_lines.hyper` (+ `tableau_data/sales_lines.csv`) | invoice line (1,021,254) | revenue, products, countries, trends |
| `tableau_build/customers.hyper` | registered customer (5,852) | RFM segments, customer value |
| `tableau_build/cohort_retention.hyper` | cohort month × months since first order (325) | retention heatmap |
| `tableau_build/cleaning_log.hyper` | cleaning step (9) | the "where did the rows go" chart |
| `sql/01_clean_lines.sql` | — | dedupe, classify, standardise |
| `sql/02_customers.sql` | — | per-customer totals and RFM scoring |
| `sql/03_cohorts.sql` | — | monthly cohort retention |

---

## 1. Cleaning log (for your portfolio page)

| Problem in raw data | What the SQL does | Rows |
|---|---|---|
| Two Excel sheets overlap (Dec 2010), and some lines were entered twice | `SELECT DISTINCT` on all columns | 34,335 removed |
| Postage and carriage lines (`POST`, `DOT`, `C2`) mixed in with products | Classified and removed: shipping, not merchandise | 3,788 removed |
| Fees, manual entries, discounts, samples, test products, gift vouchers (`M`, `D`, `AMAZONFEE`, `BANK CHARGES`, `TEST001`, `gift_…`) | Classified and removed | 2,024 removed |
| Negative quantities with no cancellation invoice ("damaged", "missing", "check") | Stock write-offs, not sales: removed | 3,393 removed |
| Zero-price lines | Removed (no revenue to report) | 2,571 removed |
| Bad-debt adjustments (`A` invoices, −£44k each) | Accounting entries: removed | 6 removed |
| Cancellations (`C` invoices) | **Kept** as `line_type = Return` with negative revenue, so net revenue is correct | 17,914 kept |
| Same product code with several spellings (648 codes) | One name per code: the most common wording on sales | — |
| Country codes `EIRE`, `RSA`, `USA`, `Korea` | Renamed so Tableau's map recognises them | — |
| 23% of lines have no customer ID | Kept in sales as `customer_type = Guest (no ID)`; left out of customer and cohort tables | — |

Two very large orders (80,995 and 74,215 units) were cancelled straight away. They net out to zero, so use **net revenue**, not gross, when ranking products. Otherwise "Paper Craft, Little Birdie" shows up as a top-5 product from one order that never shipped.

Check: an independent pandas recalculation gives the same net revenue (£18,927,435.65) and the same row count.

## 2. Headline numbers (to write the title)

- **£18.9M net revenue**, 39,516 orders, 5,852 registered customers
- **Strong Q4 seasonality**: Sep–Nov is 36% of 2010 revenue (£3.3M of £9.1M). Nov 2010 and Nov 2011 are the peak months (£1.39M, £1.43M)
- **Customers are concentrated**: the top 10% of customers bring in 63% of revenue. "Champions" (25% of customers) bring in 70%
- **Retention is low after the first order**: in the 2010 cohorts, about 19% come back the next month and about 17% are buying again 12 months later. 28% of customers only ever ordered once
- UK = 85% of revenue. Ireland, Netherlands and Germany are next
- Returns = 3.6% of sales value

Things that would mislead if not labelled:
- **Dec 2011 is a partial month** (data ends 9 Dec). Exclude it from month-over-month comparisons, or note it.
- **The Dec 2009 cohort** includes customers who had bought before the data starts, so its retention (35%+) is inflated. Start the cohort chart at Jan 2010.

A title that states the finding: *"A Q4 business that lives on its best customers: the top 10% bring in 63% of revenue, and only about 1 in 5 new customers comes back."*

---

## 3. Connect the data (Tableau Public)

1. **Connect → To a File → More… →** `tableau_build/sales_lines.hyper`. (If your Tableau Public version doesn't list `.hyper`, use **Text file →** `tableau_data/sales_lines.csv` instead. It's the same data.)
2. Add `customers.hyper`, `cohort_retention.hyper` and `cleaning_log.hyper` as **separate data sources** (Data → New Data Source). Don't relate them. Each table is already at the right level of detail.
3. Check types: `customer_id` → **String** (so Tableau doesn't sum it). `invoice_date`, `cohort_month`, `first_order_date`, `last_order_date` → Date. `country` → Geographic role → Country/Region.

## 4. Calculated fields (in `sales_lines`)

| Name | Formula | Format |
|---|---|---|
| Net revenue | `SUM([revenue])` | £ 0 dp, or £#,##0,K |
| Gross sales | `SUM(IF [line_type] = 'Sale' THEN [revenue] END)` | £ |
| Returns | `-SUM(IF [line_type] = 'Return' THEN [revenue] END)` | £ |
| Return rate | `[Returns] / [Gross sales]` | % 1 dp |
| Orders | `COUNTD(IF [line_type] = 'Sale' THEN [invoice] END)` | number |
| Avg order value | `[Gross sales] / [Orders]` | £ 2 dp |
| Customers | `COUNTD([customer_id])` | number |
| Full month | `[invoice_date] < #2011-12-01#` | filter = True on trend charts |

## 5. The sheets

### A. Monthly revenue trend (`sales_lines`)
Columns: `MONTH(invoice_date)` (continuous). Rows: `Net revenue`. Filter `Full month` = True. Mark: Line or Area. Colour: `YEAR(invoice_date)`, or keep one colour and annotate the two November peaks.

### B. Revenue by country (`sales_lines`)
Filled map with `country` and `Net revenue` on Colour. The UK dominates and washes out the map, so either filter `market = International` or add a bar chart of the top 10 non-UK countries next to it.

### C. Top products (`sales_lines`)
Rows: `product`. Columns: `Net revenue`. Top 15 filter (product → Filter → Top → By field → Net revenue). Tooltip: `SUM(quantity)`, `Return rate`.

### D. Customer segments (`customers`)
Rows: `segment`. Columns: `CNT(customer_id)` and `SUM(net_revenue)` side by side, or a single bar of `% of revenue` (`SUM([net_revenue]) / TOTAL(SUM([net_revenue]))`). This shows that 25% of customers bring in 70% of revenue.
Optional scatter: `recency_days` (x) vs `orders` (y), size `net_revenue`, colour `segment`.

### E. Cohort retention heatmap (`cohort_retention`)
Rows: `cohort_month` (exact month, discrete). Columns: `months_since_first` (discrete). Mark: Square. Colour: `AVG(retention_rate)` (sequential). Label: `retention_rate` as %. Filter `cohort_month` ≥ Jan 2010 and `months_since_first` ≥ 1. Month 0 is always 100% and flattens the colour scale.

### F. Where the rows went (`cleaning_log`)
Rows: `step`, sorted by `step_order`. Columns: `SUM(rows_affected)`. Colour: `action` (Kept / Removed). Leave out the "Raw rows" input row. Good for showing the data work on a portfolio page.

### G. KPIs (`sales_lines`)
One Text sheet with Measure Names on Columns: Net revenue, Orders, Customers, Avg order value, Return rate.

## 6. Dashboard

1. Size 1200 × 1400 (fixed). Title band with the finding above.
2. Row 1: KPI sheet (G).
3. Row 2: Monthly trend (A), full width.
4. Row 3: Segments (D) | Cohort heatmap (E).
5. Row 4: Top products (C) | Country (B).
6. Bottom: Cleaning (F) + an "About the data" text box (source, date range, partial Dec 2011, guest customers excluded from customer charts).
7. Filters: `market` and `customer_type` on the `sales_lines` sheets (Apply to → All using this data source). The customer and cohort sheets come from their own sources, so say that in the About box.
