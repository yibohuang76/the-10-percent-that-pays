# The 10% That Pays

A sales and customer dashboard for a UK online gift wholesaler, built from two years of invoice data (Dec 2009 – Dec 2011, about 1 million lines). The top 10% of customers bring in 63% of revenue, and most new customers never order a second time.

The data is cleaned with SQL, and the report is built in Power BI (with an earlier Tableau version). The commentary is drafted by Claude, and every number in it is checked against the data by code.

**[View the report as a PDF](The%2010%25%20That%20Pays.pdf)** · **[Download the Power BI file (.pbix)](The%2010%25%20That%20Pays.pbix)** (opens in the free Power BI Desktop; the data is saved inside)

## What's in the report

| Page | What it shows |
|---|---|
| Sales | Net revenue, orders, customers, average order value and return rate; monthly revenue; top 10 products and international markets |
| Customers & data | Cohort retention for 2010's new customers, revenue vs customer share by segment, and where the raw rows went during cleaning |
| Early signals | Six monthly leading indicators compared with the same month a year earlier, with commentary drafted by Claude |
| Number checks | Every number in the commentary, matched to the data and recomputed independently |

All amounts are in US dollars, converted from British pounds at a fixed $1.58 per £1.

## How the numbers are checked

The commentary is only shown if it passes three checks in [`commentary.py`](commentary.py):

1. **The data is computed twice.** SQL ([`sql/04_indicators.sql`](sql/04_indicators.sql)) builds the monthly indicators. pandas then recomputes all 240 values on its own from the cleaned invoice lines, and drafting stops if any value disagrees.
2. **The facts are computed twice.** About 37 facts for the latest month (values, year-ago values, changes) are derived from both the SQL and the pandas figures, and must agree.
3. **Every number in the text must be backed by a fact.** Claude has to say which fact each number came from. Code then checks that the number matches at the precision written, with the right unit (% vs percentage points) and the right direction ("rose" vs "fell"). Numbers that aren't linked to a fact fail.

A draft with errors goes back to Claude with the list of failures. Sentences that still fail are dropped. The results are saved in [`tableau_data/commentary_checks.csv`](tableau_data/commentary_checks.csv) and shown on the Number checks page.

The November 2011 commentary in this repo was drafted by Claude (Opus 5.5, in Claude Code) and passed all checks: 16 numbers, 0 wrong.

## Pipeline

| Step | File | What it does |
|---|---|---|
| Clean | [`clean_retail.py`](clean_retail.py), [`sql/01–04`](sql) | Loads the Excel file into Tableau's Hyper engine and cleans it with SQL: duplicates, postage, fees and write-offs removed, returns netted off, customers scored, cohorts and monthly indicators built |
| Check and draft | [`commentary.py`](commentary.py) | Recomputes the indicators in pandas, builds the facts, asks Claude for commentary through the Claude API, and checks every number |
| Build Power BI | [`build_powerbi.py`](build_powerbi.py) | Generates the Power BI project: the model (Power Query and DAX measures) and all four report pages |
| Build Tableau | [`build_workbook.py`](build_workbook.py) | Generates the Tableau workbook |
| Refresh | [`refresh.py`](refresh.py), [`schedule_refresh.ps1`](schedule_refresh.ps1) | Runs the whole chain when the source data or code changes; can be scheduled daily on Windows |

More detail is in [POWERBI_GUIDE.md](POWERBI_GUIDE.md) and [TABLEAU_GUIDE.md](TABLEAU_GUIDE.md).

## Run it yourself

Needs Python 3.10+ with `pandas`, `python-calamine`, `tableauhyperapi` and `anthropic`.

1. Download the dataset (link below) and run `python -I clean_retail.py path\to\online_retail_II.xlsx`.
2. Check the included commentary against your data: `python -I commentary.py --draft drafts\2011-11.json`.
3. Build the Power BI project: `python -I build_powerbi.py`, then open `powerbi\The 10% That Pays.pbip` and click Refresh.

Drafting new commentary through the API needs your own Claude Console sign-in (`ant auth login`) or an `ANTHROPIC_API_KEY`.

The large files are not in this repo: the raw dataset and the 148 MB cleaned `sales_lines.csv` are rebuilt by step 1.

## Data

[Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii), UCI Machine Learning Repository (Daqing Chen, 2019), licensed CC BY 4.0. It covers every transaction of a UK-based, non-store online retailer from 1 Dec 2009 to 9 Dec 2011.
