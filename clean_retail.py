"""Clean the UCI Online Retail II data into Tableau-ready tables, using SQL in Tableau's own Hyper engine.

Usage:  python -I clean_retail.py <path-to-online_retail_II.xlsx>

Steps:
  1. Python reads both Excel sheets once and caches them as raw/online_retail_II.csv.
  2. Hyper loads that CSV into a `raw` table and runs sql/01_*.sql, 02_*.sql, 03_*.sql in order.
  3. Each output table is written twice:
       tableau_data/<table>.csv          plain CSV, for checking or for other tools
       tableau_build/<table>.hyper       Tableau extract (table Extract.Extract), what Tableau Public opens

Needs: pandas, python-calamine (fast .xlsx reader), tableauhyperapi.
"""
import sys
import time
from pathlib import Path

import json

from tableauhyperapi import (HyperProcess, Telemetry, Connection, CreateMode, TableDefinition, TableName,
                             SqlType, TypeTag, escape_string_literal as lit)

# Hyper type -> (extract column type, Tableau datatype). Text gets en_US collation like Tableau's own extracts.
TYPES = {
    TypeTag.INT: (SqlType.big_int(), "integer"), TypeTag.BIG_INT: (SqlType.big_int(), "integer"),
    TypeTag.SMALL_INT: (SqlType.big_int(), "integer"), TypeTag.DOUBLE: (SqlType.double(), "real"),
    TypeTag.NUMERIC: (SqlType.double(), "real"), TypeTag.DATE: (SqlType.date(), "date"),
    TypeTag.TIMESTAMP: (SqlType.timestamp(), "datetime"), TypeTag.TEXT: (SqlType.text(), "string"),
}

HERE = Path(__file__).resolve().parent
XLSX = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "raw" / "online_retail_II.xlsx"
RAW_CSV = HERE / "raw" / "online_retail_II.csv"
SQL_DIR = HERE / "sql"
CSV_OUT = HERE / "tableau_data"
HYPER_OUT = HERE / "tableau_build"
WORK = HYPER_OUT / "_work.hyper"
OUTPUTS = ["sales_lines", "customers", "cohort_retention", "cleaning_log", "monthly_indicators"]

CSV_OUT.mkdir(exist_ok=True)
HYPER_OUT.mkdir(exist_ok=True)


def cache_excel_as_csv():
    if RAW_CSV.exists() and RAW_CSV.stat().st_mtime >= XLSX.stat().st_mtime:
        return
    import pandas as pd
    t = time.time()
    sheets = pd.read_excel(XLSX, sheet_name=None, engine="calamine")
    df = pd.concat(sheets.values(), ignore_index=True)
    df.to_csv(RAW_CSV, index=False)
    print(f"cached {len(df):,} rows from {len(sheets)} sheets -> {RAW_CSV.name} ({time.time() - t:.0f}s)")


def run_sql_file(con, path):
    # Statements are separated by ';' at line end; comments are '--' lines.
    text = "\n".join(l for l in path.read_text(encoding="utf-8").splitlines() if not l.strip().startswith("--"))
    for stmt in (s.strip() for s in text.split(";\n")):
        stmt = stmt.rstrip(";").strip()
        if stmt:
            con.execute_command(stmt)


def main():
    cache_excel_as_csv()
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU) as hp:
        with Connection(hp.endpoint, str(WORK), CreateMode.CREATE_AND_REPLACE) as con:
            con.execute_command("""CREATE TABLE raw (invoice TEXT, stock_code TEXT, description TEXT,
                quantity INT, invoice_date TIMESTAMP, price DOUBLE PRECISION,
                customer_id DOUBLE PRECISION, country TEXT)""")
            n = con.execute_command(f"COPY raw FROM {lit(str(RAW_CSV))} WITH (FORMAT csv, HEADER)")
            print(f"loaded {n:,} raw rows")

            for f in sorted(SQL_DIR.glob("*.sql")):
                run_sql_file(con, f)
                print(f"ran {f.name}")

            schema = {}
            for table in OUTPUTS:
                csv_path = CSV_OUT / f"{table}.csv"
                con.execute_command(f"COPY (SELECT * FROM {table}) TO {lit(str(csv_path))} WITH (FORMAT csv, HEADER)")

                hyper_path = HYPER_OUT / f"{table}.hyper"
                tmp = hyper_path.with_suffix(".hyper.new")
                tmp.unlink(missing_ok=True)  # left over from a failed run
                con.catalog.create_database(str(tmp))
                con.catalog.attach_database(str(tmp), alias="o")
                con.execute_command('CREATE SCHEMA o."Extract"')
                src = con.catalog.get_table_definition(TableName("_work", "public", table))
                cols, schema[table] = [], []
                for c in src.columns:
                    sql_type, tab_type = TYPES[c.type.tag]
                    name = c.name.unescaped
                    cols.append(TableDefinition.Column(name, sql_type, collation="en_US" if tab_type == "string" else None))
                    schema[table].append([name, tab_type])
                con.catalog.create_table(TableDefinition(TableName("o", "Extract", "Extract"), cols))
                sql_name = {"integer": "BIGINT", "real": "DOUBLE PRECISION", "date": "DATE", "datetime": "TIMESTAMP", "string": "TEXT"}
                casts = ", ".join(f'CAST("{n}" AS {sql_name[t]})' for n, t in schema[table])
                con.execute_command(f'INSERT INTO o."Extract"."Extract" SELECT {casts} FROM "_work".public.{table}')
                con.catalog.detach_database("o")
                rows = con.execute_scalar_query(f"SELECT count(*) FROM {table}")
                print(f"wrote {table}: {rows:,} rows")

            (HYPER_OUT / "schema.json").write_text(json.dumps(schema, indent=1), encoding="utf-8")
            print("\nCleaning log")
            for step, n, _, action in con.execute_list_query("SELECT * FROM cleaning_log ORDER BY step_order, rows_affected DESC"):
                print(f"  {action:8} {step:28} {n:>10,}")
            print("\nHeadline numbers")
            q = {
                "Net revenue": "SELECT sum(revenue) FROM sales_lines",
                "Orders": "SELECT count(DISTINCT invoice) FROM sales_lines WHERE line_type = 'Sale'",
                "Registered customers": "SELECT count(*) FROM customers",
                "Return rate (value)": "SELECT -sum(CASE WHEN line_type='Return' THEN revenue END) / sum(CASE WHEN line_type='Sale' THEN revenue END) FROM sales_lines",
                "One-time buyers": "SELECT avg(one_time_buyer) FROM customers",
                "UK share of revenue": "SELECT sum(CASE WHEN market='United Kingdom' THEN revenue END) / sum(revenue) FROM sales_lines",
                "Guest share of revenue": "SELECT sum(CASE WHEN customer_type<>'Registered' THEN revenue END) / sum(revenue) FROM sales_lines",
            }
            for k, sql in q.items():
                print(f"  {k:24} {con.execute_scalar_query(sql)}")

    # Swap new extracts in only after everything succeeded.
    for table in OUTPUTS:
        p = HYPER_OUT / f"{table}.hyper"
        p.with_suffix(".hyper.new").replace(p)
    WORK.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
