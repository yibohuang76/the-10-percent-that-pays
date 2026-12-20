# The 10% That Pays: Power BI version

Same data and story as the Tableau workbook, rebuilt as a Power BI project (`.pbip`). The SQL cleaning is unchanged. Power BI reads the cleaned CSVs in `tableau_data\`, and all amounts are in US dollars ($1.58 per £1).

## Open it

1. Install **Power BI Desktop** (free, Windows only, from the Microsoft Store).
2. Open `powerbi\The 10% That Pays.pbip`.
3. The project already holds a saved copy of the data (`.pbi\cache.abf`), so it opens with every chart filled. If you copy the project without that folder, or the CSVs change, click **Home → Refresh** (about a minute for the 1M sales rows).
4. If you move the project, update the CSV folder: **Transform data → Edit parameters → DataFolder** (keep the trailing `\`).
5. To share it: **File → Save as** a `.pbix` file, or **Publish** to the Power BI service.

To rebuild everything (data, indicators, commentary and the Power BI project) in one go:

```powershell
python -I refresh.py --force
```

## Beyond the Tableau version

### Monthly leading indicators (page 3, Early signals)

Revenue tells you what already happened. These six indicators move first. `sql/04_indicators.sql` computes them for every full month:

| Indicator | Definition | Why it leads |
|---|---|---|
| New customers | Registered customers placing their first order | Next year's loyal customers |
| Returning customers | Active this month and in an earlier month | The base that pays the bills |
| Month-1 retention | Last month's new customers who ordered again this month | Whether new customers stick |
| Customers gone quiet | Customers who reached 90 days without an order this month | Revenue about to be lost (higher is worse) |
| Average order value | Gross sales per order | Order size |
| Return rate | Returns as a share of gross sales | Quality and fit problems (higher is worse) |

The scoreboard compares the latest full month with the same month a year earlier, because the business is very seasonal. Two cells are left blank on purpose. In the first month of data, every customer looks new. And no one can have gone 90 days quiet until three months in.

Two years of data is too short to prove that these indicators predict revenue, so treat them as signals to watch. New-customer counts in 2010 are also slightly overstated, because the data starts in December 2009 and some "new" customers had bought before.

### Commentary drafted by Claude, every number checked (pages 3 and 4)

`commentary.py` builds about 37 facts for the latest month and sends them to Claude (`claude-opus-5-5`, structured JSON output). The facts are the values, the year-ago values and the changes. Claude writes 4–6 sentences. For every number it writes, it must name the fact the number came from. Code then checks the draft in three layers:

1. **The data itself:** every monthly indicator from SQL (240 cells) is recomputed independently in pandas from `sales_lines.csv`. If any cell disagrees, no commentary is drafted.
2. **The facts:** every fact is derived from both the SQL and the pandas figures, and the two must agree.
3. **The words:** every number in the text must link to a fact and match it at the precision written: `$2.3M` passes for $2,254,899, `$2.4M` doesn't. The unit must be right (a percentage-point change can't be written as a percentage), and so must the direction ("rose" vs "fell"). Numbers that aren't linked to a fact fail too.

A draft with problems goes back to Claude with the list of failures, up to 3 attempts. Any sentence that still fails is dropped. Page 4 lists every number, its fact, the SQL value, the recomputed value and the result.

The November 2011 commentary that ships with the project was written by Claude in Claude Code and passed the same checks (16 numbers, 0 wrong). Its draft is `drafts\2011-11.json`. Re-check it any time:

```powershell
python -I commentary.py --draft drafts\2011-11.json
```

**Current setup: no API key.** Automated refreshes don't draft commentary. This dataset never gets a new month, so that changes nothing in practice. If you add new data, ask Claude Code to draft the month's commentary as a `drafts\YYYY-MM.json` file, then check it with `commentary.py --draft`, as was done for November 2011.

**Optional: signing in, so automated runs can draft new commentary:** the API call needs your Claude Console credentials. Either install Anthropic's `ant` CLI and run `ant auth login`, which opens a browser sign-in. That is a Console account, separate from claude.ai, and usage is billed to that Console organization. Or create an API key in the Console and set it as a user environment variable named `ANTHROPIC_API_KEY`. Without either, refreshes still rebuild everything else and keep the last checked commentary for the month. They never show an unchecked draft.

The request turns on server-side fallbacks (`fallbacks: "default"`). If a safety classifier declines the request, the API retries it on a fallback model, and the refresh log names the model that actually wrote the draft.

### Automated refresh

`refresh.py` runs the whole chain: `clean_retail.py` → `commentary.py` → `build_powerbi.py`. It stops early when neither the source file nor the pipeline code has changed, so it's cheap to run often and only calls Claude when there is something new. When the data changes, it deletes the Power BI data cache. Power BI then asks for a refresh on open, instead of showing old charts beside new commentary.

A Windows scheduled task, **The 10% That Pays - refresh**, runs it every day at 7:00 AM. It runs only while you're signed in to Windows, catches up after a missed run, and needs no admin rights. Results go to `refresh\history.log`, and the full output of the latest run goes to `refresh\last_run.log`.

```powershell
.\schedule_refresh.ps1 -At "18:30"
```

```powershell
.\schedule_refresh.ps1 -Remove
```

Power BI Desktop has no scheduler of its own. The CSVs, commentary and project update on schedule, but the charts update the next time you click **Refresh** in Desktop. For fully hands-off chart refreshes, publish to the Power BI service and set a scheduled refresh there. Reading local CSVs from the service needs an on-premises data gateway.

The headline text on pages 1 and 2 ("The top 10% of customers bring in 63% of revenue") is fixed text written for this dataset. Pages 3 and 4 come entirely from the data, so they stay correct after a refresh.

## What's in it

| File | What it holds |
|---|---|
| `powerbi\The 10% That Pays.pbip` | The file you open |
| `…SemanticModel\definition\tables\*.tmdl` | One table per CSV: Power Query (M) load steps, column types and DAX measures |
| `…SemanticModel\definition\expressions.tmdl` | The `DataFolder` parameter |
| `…SemanticModel\definition\relationships.tmdl` | customers → sales_lines on `customer_id` |
| `…Report\report.json` | All four report pages and every visual |
| `build_powerbi.py` | Generates all of the above |
| `sql\04_indicators.sql` | Monthly leading indicators |
| `commentary.py` | Independent recompute, Claude drafting, number checks |
| `refresh.py`, `schedule_refresh.ps1` | The one-command refresh and its daily schedule |

**Page 1, Sales:** headline, Market slicer, 5 KPI cards (net revenue, orders, customers, average order value, return rate), monthly revenue line, top 10 products, top 10 markets outside the UK. The slicer filters every visual on this page.

**Page 2, Customers & data:** cohort retention matrix with a teal colour scale, revenue vs customer share by RFM segment, "where the rows went" cleaning chart, and a data note.

**Page 3, Early signals:** indicator scoreboard (latest month vs a year earlier), Claude's commentary with its source line, and monthly charts for the six indicators.

**Page 4, Number checks:** counts of numbers checked and wrong, data cells recomputed and in disagreement, and the number-by-number table.

## DAX measures

| Table | Measure | DAX |
|---|---|---|
| sales_lines | Net revenue | `SUM(sales_lines[revenue])` |
| sales_lines | Gross sales | `CALCULATE(SUM(sales_lines[revenue]), sales_lines[line_type] = "Sale")` |
| sales_lines | Returns | `-CALCULATE(SUM(sales_lines[revenue]), sales_lines[line_type] = "Return")` |
| sales_lines | Return rate | `DIVIDE([Returns], [Gross sales])` |
| sales_lines | Orders | `CALCULATE(DISTINCTCOUNT(sales_lines[invoice]), sales_lines[line_type] = "Sale")` |
| sales_lines | Customers | `CALCULATE(DISTINCTCOUNTNOBLANK(sales_lines[customer_id]), sales_lines[line_type] = "Sale")` |
| sales_lines | Avg order value | `DIVIDE([Gross sales], [Orders])` |
| sales_lines | Monthly revenue | `IF(MAX(sales_lines[month_start]) <= MAX(monthly_indicators[month]), [Net revenue])`, which stops at the last full month |
| sales_lines | Top 10 product revenue | `IF(MIN(sales_lines[product_rank]) <= 10, [Net revenue])` |
| sales_lines | Top 10 market revenue | blank for the UK, else `[Net revenue]` when `intl_country_rank <= 10` |
| customers | Share of revenue | `DIVIDE(SUM(customers[net_revenue]), CALCULATE(SUM(customers[net_revenue]), ALL(customers)))` |
| customers | Share of customers | `DIVIDE([Customer count], CALCULATE([Customer count], ALL(customers)))` |
| cohort_retention | Retention | average `retention_rate` for 2010 cohorts, months 1–12 only |
| cleaning_log | Rows kept / Rows removed | `rows_affected` split by `action` |
| monthly_indicators | New customers (month), Returning customers (month), Customers gone quiet | `SUM` of the column (one row per month) |
| monthly_indicators | Month-1 retention, Order value (month), Return rate (month) | `AVERAGE` of the column |
| refresh_log | Numbers checked, Numbers wrong, Cells recomputed, Cells that disagree | from the latest run of `commentary.py` |

Expected values with no filter: $29.9M net revenue, 39,516 orders, 5,852 customers, 3.6% return rate.

Tested in Power BI Desktop 2.161 (December 2026). When you save in Desktop, it converts `report.json` to its folder format (`definition\pages\…`). Running `build_powerbi.py` again replaces that with a fresh `report.json`, so make lasting layout changes in the script, or stop using the script once you edit in Desktop.

`build_powerbi.py` copies Power BI's newest built-in base theme into the project; without one, the report won't render. If a Power BI update moves the install folder, update `BASE_THEMES` at the top of the script.

## Building it by hand

If you'd rather build the report yourself:

1. **Get data → Text/CSV** and load the CSV files in `tableau_data\`. In Power Query, filter out the `Input` row of `cleaning_log`, and add a `month_start` column to `sales_lines` (**Add column → Date → Month → Start of month** on `invoice_date`).
2. **Model view:** relate `customers[customer_id]` to `sales_lines[customer_id]` (one-to-many). Sort `cleaning_log[step]` by `step_order`.
3. Create the measures in the table above.
4. Build the visuals listed under "What's in it", using the colours below.

Colours: page `#F5F4F0`, cards `#FFFFFF`, teal `#0F766E`, light teal `#4FA89D`, grey `#CFD4DC`, text `#111827`, muted text `#6B7280`.
