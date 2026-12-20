"""Build "The 10% That Pays" as a Power BI project (.pbip) from the cleaned CSVs.

Run clean_retail.py first (it writes tableau_data/*.csv and tableau_build/schema.json). Then:

    python -I build_powerbi.py

Writes powerbi/:
  The 10% That Pays.pbip                 <- open this in Power BI Desktop, then Home > Refresh
  The 10% That Pays.SemanticModel/      tables (Power Query M), DAX measures, relationship  (TMDL text)
  The 10% That Pays.Report/             two report pages with all visuals                     (report.json)

The model reads the CSVs from the folder in the DataFolder parameter (Transform data > Manage parameters).
"""
import json
import os
import shutil
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA = json.loads((HERE / "tableau_build" / "schema.json").read_text(encoding="utf-8"))
# Written by commentary.py (not by SQL), so their columns are listed here.
SCHEMA.update({
    "indicator_scoreboard": [["row_order", "integer"], ["indicator", "string"], ["latest", "string"],
                             ["year_ago", "string"], ["change", "string"], ["signal", "string"]],
    "commentary": [["position", "integer"], ["text", "string"], ["numbers", "integer"], ["status", "string"]],
    "commentary_checks": [["position", "integer"], ["sentence", "string"], ["number_written", "string"],
                          ["fact", "string"], ["fact_label", "string"], ["value_in_data", "string"],
                          ["value_recomputed", "string"], ["result", "string"]],
    "refresh_log": [["refreshed_at", "string"], ["latest_month", "string"], ["drafted_by", "string"],
                    ["status", "string"], ["detail", "string"], ["attempts", "integer"],
                    ["numbers_checked", "integer"], ["numbers_failed", "integer"], ["sentences_dropped", "integer"],
                    ["indicator_cells_checked", "integer"], ["indicator_cells_mismatched", "integer"]],
})
LOG = HERE / "tableau_data" / "refresh_log.csv"
LATEST_MONTH = ""
if LOG.exists():
    import csv
    with open(LOG, encoding="utf-8") as f:
        LATEST_MONTH = next(csv.DictReader(f), {}).get("latest_month", "")
# PBI_DATA_FOLDER overrides the CSV folder, e.g. to save a shareable .pbix without this PC's paths.
DATA_FOLDER = os.environ.get("PBI_DATA_FOLDER") or str(HERE / "tableau_data") + "\\"
NAME = "The 10% That Pays"
START_PAGE = int(sys.argv[1]) - 1 if len(sys.argv) > 1 else 0  # optional: page to open on
OUT = HERE / "powerbi"
SM = OUT / f"{NAME}.SemanticModel"
RP = OUT / f"{NAME}.Report"

TEAL, TEAL_MID, TEAL_PALE, CORAL = "#0F766E", "#4FA89D", "#EEF7F5", "#E76F51"
INK, MUTED, GREY, BG, WHITE = "#111827", "#6B7280", "#CFD4DC", "#F5F4F0", "#FFFFFF"
SEMI, BOOK = "Segoe UI Semibold", "Segoe UI"
BASE_THEMES = Path(r"C:\Program Files\WindowsApps\Microsoft.MicrosoftPowerBIDesktop_2.161.851.0_x64__8wekyb3d8bbwe\bin\WebView2Resources\minerva\sharedresources\BaseThemes")


def tag(*parts):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "ten-percent/" + "/".join(parts)))


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


# ---- semantic model (TMDL) -------------------------------------------------------
M_TYPE = {"integer": "Int64.Type", "real": "type number", "date": "type date", "datetime": "type datetime", "string": "type text"}
TMDL_TYPE = {"integer": "int64", "real": "double", "date": "dateTime", "datetime": "dateTime", "string": "string"}
# Numbers that are labels or ranks, not amounts to add up.
NO_SUM = {"customer_id", "invoice_hour", "product_rank", "intl_country_rank", "step_order", "months_since_first",
          "r_score", "f_score", "m_score", "recency_days", "position", "row_order", "attempts"}
MONEY = {"unit_price", "revenue", "gross_revenue", "returned_value", "net_revenue", "avg_order_value", "gross_sales"}

EXTRA_STEPS = {  # table -> (extra M steps, extra columns [(name, type)])
    "sales_lines": ('    AddMonth = Table.AddColumn(Typed, "month_start", each Date.StartOfMonth([invoice_date]), type date)',
                    [("month_start", "date")]),
    "cleaning_log": ('    AddMonth = Table.SelectRows(Typed, each [action] <> "Input")', []),
}

MEASURES = {  # table -> [(name, DAX, format)]
    "sales_lines": [
        ("Net revenue", "SUM(sales_lines[revenue])", r"\$#,0"),
        ("Net revenue ($M)", "DIVIDE([Net revenue], 1000000)", r'\$#,0.0"M"'),
        ("Gross sales", 'CALCULATE(SUM(sales_lines[revenue]), sales_lines[line_type] = "Sale")', r"\$#,0"),
        ("Returns", '-CALCULATE(SUM(sales_lines[revenue]), sales_lines[line_type] = "Return")', r"\$#,0"),
        ("Return rate", "DIVIDE([Returns], [Gross sales])", "0.0%"),
        ("Orders", 'CALCULATE(DISTINCTCOUNT(sales_lines[invoice]), sales_lines[line_type] = "Sale")', "#,0"),
        ("Customers", 'CALCULATE(DISTINCTCOUNTNOBLANK(sales_lines[customer_id]), sales_lines[line_type] = "Sale")', "#,0"),
        ("Avg order value", "DIVIDE([Gross sales], [Orders])", r"\$#,0"),
        # Dec 2011 is a partial month (data ends 9 Dec), so the trend leaves it out.
        # monthly_indicators holds full months only, so the trend stops at the last full month.
        ("Monthly revenue", "IF(MAX(sales_lines[month_start]) <= MAX(monthly_indicators[month]), [Net revenue])",
         r"\$#,0"),
        ("Top 10 product revenue", "IF(MIN(sales_lines[product_rank]) <= 10, [Net revenue])", r"\$#,0"),
        ("Top 10 market revenue",
         "VAR r = MIN(sales_lines[intl_country_rank])\nRETURN IF(NOT ISBLANK(r) && r <= 10, [Net revenue])", r"\$#,0"),
    ],
    "customers": [
        ("Customer count", "COUNTROWS(customers)", "#,0"),
        ("Share of revenue",
         "DIVIDE(SUM(customers[net_revenue]), CALCULATE(SUM(customers[net_revenue]), ALL(customers)))", "0%"),
        ("Share of customers", "DIVIDE([Customer count], CALCULATE([Customer count], ALL(customers)))", "0%"),
    ],
    "cohort_retention": [
        # 2010 cohorts, 1-12 months after the first order. The Dec 2009 cohort includes earlier buyers.
        ("Retention",
         "VAR m = SELECTEDVALUE(cohort_retention[months_since_first])\n"
         "VAR c = SELECTEDVALUE(cohort_retention[cohort_month])\n"
         "RETURN IF(m >= 1 && m <= 12 && YEAR(c) = 2010, AVERAGE(cohort_retention[retention_rate]))", "0%"),
    ],
    "cleaning_log": [
        ("Rows kept", 'CALCULATE(SUM(cleaning_log[rows_affected]), cleaning_log[action] = "Kept")', "#,0"),
        ("Rows removed", 'CALCULATE(SUM(cleaning_log[rows_affected]), cleaning_log[action] = "Removed")', "#,0"),
    ],
}
MEASURES["monthly_indicators"] = [
    ("New customers (month)", "SUM(monthly_indicators[new_customers])", "#,0"),
    ("Returning customers (month)", "SUM(monthly_indicators[returning_customers])", "#,0"),
    ("Month-1 retention", "AVERAGE(monthly_indicators[m1_retention])", "0%"),
    ("Customers gone quiet", "SUM(monthly_indicators[lapsed_customers])", "#,0"),
    ("Order value (month)", "AVERAGE(monthly_indicators[avg_order_value])", r"\$#,0"),
    ("Return rate (month)", "AVERAGE(monthly_indicators[return_rate])", "0.0%"),
]
MEASURES["refresh_log"] = [
    ("Numbers checked", "SUM(refresh_log[numbers_checked])", "#,0"),
    ("Numbers wrong", "MAX(0, SUM(refresh_log[numbers_failed]))", "#,0"),
    ("Cells recomputed", "SUM(refresh_log[indicator_cells_checked])", "#,0"),
    ("Cells that disagree", "SUM(refresh_log[indicator_cells_mismatched])", "#,0"),
    ("Commentary source",
     'VAR st = SELECTEDVALUE(refresh_log[status])\n'
     'RETURN IF(st = "Not drafted", "Commentary not drafted: " & SELECTEDVALUE(refresh_log[detail]),\n'
     '    "By " & SELECTEDVALUE(refresh_log[drafted_by]) & " · " & FORMAT([Numbers checked], "#,0")\n'
     '    & " numbers checked, " & FORMAT([Numbers wrong], "#,0") & " wrong · refreshed "\n'
     '    & SELECTEDVALUE(refresh_log[refreshed_at]))', None),
]
SORT_BY = {("cleaning_log", "step"): "step_order", ("indicator_scoreboard", "indicator"): "row_order",
           ("commentary", "text"): "position"}


def table_tmdl(table, cols):
    extra_step, extra_cols = EXTRA_STEPS.get(table, (None, []))
    out = [f"table {table}", f"\tlineageTag: {tag(table)}", ""]
    for name, dax, fmt in MEASURES.get(table, []):
        lines = dax.split("\n")
        if len(lines) == 1:
            out.append(f"\tmeasure '{name}' = {dax}")
        else:
            out.append(f"\tmeasure '{name}' =")
            out += [f"\t\t\t{l}" for l in lines]
        out += ([f"\t\tformatString: {fmt}"] if fmt else []) + [f"\t\tlineageTag: {tag(table, 'm', name)}", ""]
    for name, t in cols + extra_cols:
        out += [f"\tcolumn {name}", f"\t\tdataType: {TMDL_TYPE[t]}"]
        if t in ("date", "datetime"):
            out.append("\t\tformatString: yyyy-mm-dd" if t == "date" else "\t\tformatString: General Date")
        elif name in MONEY:
            out.append(r"\t\tformatString: \$#,0.00".replace(r"\t", "\t"))
        elif t == "integer":
            out.append("\t\tformatString: 0")
        out.append(f"\t\tlineageTag: {tag(table, 'c', name)}")
        summ = "sum" if t in ("integer", "real") and name not in NO_SUM else "none"
        out.append(f"\t\tsummarizeBy: {summ}")
        out.append(f"\t\tsourceColumn: {name}")
        if (table, name) in SORT_BY:
            out.append(f"\t\tsortByColumn: {SORT_BY[(table, name)]}")
        out.append("")
        out.append("\t\tannotation SummarizationSetBy = Automatic")
        if t == "date":
            out += ["", "\t\tannotation UnderlyingDateTimeDataType = Date"]
        out.append("")
    types = ", ".join(f'{{"{n}", {M_TYPE[t]}}}' for n, t in cols)
    last = "AddMonth" if extra_step else "Typed"
    m = [
        "let",
        f'    Source = Csv.Document(File.Contents(DataFolder & "{table}.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
        "    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
        f'    Typed = Table.TransformColumnTypes(Headers, {{{types}}}, "en-US"){"," if extra_step else ""}',
    ] + ([extra_step] if extra_step else []) + ["in", f"    {last}"]
    out += [f"\tpartition {table} = m", "\t\tmode: import", "\t\tsource ="] + [f"\t\t\t\t{l}" for l in m]
    out += ["", "\tannotation PBI_ResultType = Table", ""]
    return "\n".join(out)


def build_model():
    write(SM / "definition.pbism", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/definitionProperties/1.0.0/schema.json",
        "version": "4.0", "settings": {}}, indent=2))
    write(SM / ".platform", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": tag("sm")}}, indent=2))
    d = SM / "definition"
    write(d / "database.tmdl", "database\n\tcompatibilityLevel: 1567\n\n")
    tables = list(SCHEMA)
    write(d / "model.tmdl", "\n".join([
        "model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
        "\tsourceQueryCulture: en-US", "\tdataAccessOptions", "\t\tlegacyRedirects", "\t\treturnErrorValuesAsNull", "",
        "annotation PBI_QueryOrder = " + json.dumps(["DataFolder"] + tables), "",
        "annotation __PBI_TimeIntelligenceEnabled = 0", "",
    ] + [f"ref table {t}" for t in tables] + [""]))
    write(d / "expressions.tmdl", "\n".join([
        f'expression DataFolder = "{DATA_FOLDER}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]',
        f"\tlineageTag: {tag('DataFolder')}", "", "\tannotation PBI_ResultType = Text", "",
    ]))
    write(d / "relationships.tmdl", "\n".join([
        f"relationship {tag('rel', 'customers')}", "\tfromColumn: sales_lines.customer_id",
        "\ttoColumn: customers.customer_id", "",
    ]))
    for t, cols in SCHEMA.items():
        write(d / "tables" / f"{t}.tmdl", table_tmdl(t, cols))


# ---- report (report.json) ---------------------------------------------------------
def lit(v):
    return {"expr": {"Literal": {"Value": v}}}


def s(text):
    return lit("'" + text.replace("'", "''") + "'")


def color(c):
    return {"solid": {"color": s(c)}}


ALIAS = {"sales_lines": "s", "customers": "c", "cohort_retention": "r", "cleaning_log": "l",
         "monthly_indicators": "i", "indicator_scoreboard": "b", "commentary": "t", "commentary_checks": "k",
         "refresh_log": "g"}


class Q:
    """Builds a visual's projections and prototypeQuery."""

    def __init__(self):
        self.ents, self.select, self.proj, self.order = [], [], {}, []

    def _src(self, ent):
        if ent not in self.ents:
            self.ents.append(ent)
        return {"SourceRef": {"Source": ALIAS[ent]}}

    def add(self, role, ent, prop, measure=False, active=False):
        kind = "Measure" if measure else "Column"
        ref = f"{ent}.{prop}"
        self.select.append({kind: {"Expression": self._src(ent), "Property": prop}, "Name": ref})
        p = {"queryRef": ref}
        if active:
            p["active"] = True
        self.proj.setdefault(role, []).append(p)
        return ref

    def sort(self, ent, prop, measure=False, desc=True):
        kind = "Measure" if measure else "Column"
        self.order.append({"Direction": 2 if desc else 1,
                           "Expression": {kind: {"Expression": self._src(ent), "Property": prop}}})

    def query(self):
        q = {"Version": 2, "From": [{"Name": ALIAS[e], "Entity": e, "Type": 0} for e in self.ents],
             "Select": self.select}
        if self.order:
            q["OrderBy"] = self.order
        return q


visuals, _n = {}, [0]


def vc_common(title=None, sub=None, bg=True):
    vo = {"border": [{"properties": {"show": lit("false")}}],
          "dropShadow": [{"properties": {"show": lit("false")}}],
          "padding": [{"properties": {"top": lit("12D"), "bottom": lit("12D"), "left": lit("16D"), "right": lit("16D")}}]}
    vo["background"] = [{"properties": {"show": lit("true" if bg else "false"), "color": color(WHITE),
                                        "transparency": lit("0D")}}]
    if title:
        vo["title"] = [{"properties": {"show": lit("true"), "text": s(title), "fontColor": color(INK),
                                       "fontSize": lit("14D"), "fontFamily": s(SEMI)}}]
        if sub:
            vo["subTitle"] = [{"properties": {"show": lit("true"), "text": s(sub), "fontColor": color(MUTED),
                                              "fontSize": lit("10D"), "fontFamily": s(BOOK)}}]
    else:
        vo["title"] = [{"properties": {"show": lit("false")}}]
    return vo


def visual(page, vtype, x, y, w, h, q=None, objects=None, vc=None, names=None):
    _n[0] += 1
    name = f"v{_n[0]:03d}" + tag("v", str(_n[0]))[:8]
    sv = {"visualType": vtype, "drillFilterOtherVisuals": True}
    if q:
        sv["projections"] = q.proj
        sv["prototypeQuery"] = q.query()
    if objects:
        sv["objects"] = objects
    if names:  # display names for fields, e.g. {"table.column": "Label"}
        sv["columnProperties"] = {k: {"displayName": v} for k, v in names.items()}
    sv["vcObjects"] = vc if vc is not None else vc_common()
    cfg = {"name": name, "layouts": [{"id": 0, "position": {"x": x, "y": y, "z": _n[0] * 1000, "width": w, "height": h}}],
           "singleVisual": sv}
    visuals.setdefault(page, []).append({"x": x, "y": y, "z": _n[0] * 1000, "width": w, "height": h,
                                         "config": json.dumps(cfg), "filters": "[]"})


def textbox(page, x, y, w, h, paragraphs, bg=False):
    paras = [{"textRuns": [{"value": t, "textStyle": {"fontFamily": f, "fontSize": f"{sz}pt", "color": c}}
                           for t, sz, c, f in runs]} for runs in paragraphs]
    visual(page, "textbox", x, y, w, h, objects={"general": [{"properties": {"paragraphs": paras}}]},
           vc=vc_common(bg=bg))


def header(page, eyebrow, title, sub):
    textbox(page, 16, 4, 1000, 100, [[(eyebrow, 10, TEAL, SEMI)], [(title, 20, INK, SEMI)], [(sub, 11, MUTED, BOOK)]])


def bar_objects(series_colors, value_axis=False, label_units=1000):
    return {
        "dataPoint": [{"properties": {"fill": color(c)}, "selector": {"metadata": ref}} for ref, c in series_colors],
        "labels": [{"properties": {"show": lit("true"), "color": color(INK), "fontSize": lit("9D"),
                                   "labelDisplayUnits": lit(f"{label_units}D"), "labelPrecision": lit("0L")}}],
        "valueAxis": [{"properties": {"show": lit("true" if value_axis else "false"), "gridlineShow": lit("false"),
                                      "showAxisTitle": lit("false")}}],
        "categoryAxis": [{"properties": {"show": lit("true"), "showAxisTitle": lit("false"), "fontSize": lit("9D"),
                                         "labelColor": color("#4B5563")}}],
        "legend": [{"properties": {"show": lit("false")}}],
    }


P1, P2 = "Sales", "Customers & data"

# ---- page 1: sales ----
header(P1, "ONLINE RETAIL  ·  DEC 2009 – DEC 2011", "The top 10% of customers bring in 63% of revenue",
       "UK online gift wholesaler · amounts in US dollars ($1.58 per £1) · Market filters this page")
q = Q(); q.add("Values", "sales_lines", "market", active=True)
visual(P1, "slicer", 1056, 28, 200, 64, q,
       objects={"data": [{"properties": {"mode": s("Dropdown")}}],
                "header": [{"properties": {"show": lit("true"), "text": s("Market"), "fontColor": color(MUTED)}}]},
       vc=vc_common(bg=False))
KPIS = [("Net revenue ($M)", "Net revenue"), ("Orders", "Orders"), ("Customers", "Customers"),
        ("Avg order value", "Avg order value"), ("Return rate", "Return rate")]
for i, (m, label) in enumerate(KPIS):
    q = Q(); q.add("Values", "sales_lines", m, measure=True)
    visual(P1, "card", 24 + i * 248, 104, 236, 84, q, objects={
        "labels": [{"properties": {"color": color(INK), "fontSize": lit("26D"), "fontFamily": s(SEMI),
                                   "labelDisplayUnits": lit("1D")}}],
        "categoryLabels": [{"properties": {"show": lit("true"), "color": color(MUTED), "fontSize": lit("9D")}}],
    })
q = Q(); q.add("Category", "sales_lines", "month_start", active=True)
ref = q.add("Y", "sales_lines", "Monthly revenue", measure=True)
visual(P1, "lineChart", 24, 196, 1232, 168, q, objects={
    "dataPoint": [{"properties": {"defaultColor": color(TEAL)}}],
    "lineStyles": [{"properties": {"strokeWidth": lit("3D")}}],
    "valueAxis": [{"properties": {"showAxisTitle": lit("false"), "gridlineColor": color("#EEEEEE")}}],
    "categoryAxis": [{"properties": {"showAxisTitle": lit("false"), "gridlineShow": lit("false")}}],
}, vc=vc_common("Net revenue by month",
                "Sales build through autumn and peak every November. Dec 2011 left out (data ends 9 Dec)"))
q = Q(); q.add("Category", "sales_lines", "product", active=True)
ref = q.add("Y", "sales_lines", "Top 10 product revenue", measure=True)
q.sort("sales_lines", "Top 10 product revenue", measure=True)
visual(P1, "clusteredBarChart", 24, 372, 640, 320, q, objects=bar_objects([(ref, TEAL)]),
       vc=vc_common("Top 10 products by net revenue", "All markets, returns deducted"))
q = Q(); q.add("Category", "sales_lines", "country", active=True)
ref = q.add("Y", "sales_lines", "Top 10 market revenue", measure=True)
q.sort("sales_lines", "Top 10 market revenue", measure=True)
visual(P1, "clusteredBarChart", 676, 372, 580, 320, q, objects=bar_objects([(ref, TEAL_MID)]),
       vc=vc_common("Top 10 markets outside the UK", "The UK alone is 85% of net revenue"))

# ---- page 2: customers & data ----
header(P2, "CUSTOMERS & DATA", "Most new customers don't come back",
       "About 1 in 5 new customers orders again the next month · registered customers only")
q = Q(); q.add("Rows", "cohort_retention", "cohort_label", active=True)
q.add("Columns", "cohort_retention", "months_since_first", active=True)
ref = q.add("Values", "cohort_retention", "Retention", measure=True)
gradient = {"FillRule": {
    "Input": {"Measure": {"Expression": {"SourceRef": {"Entity": "cohort_retention"}}, "Property": "Retention"}},
    "FillRule": {"linearGradient2": {"min": {"color": {"Literal": {"Value": f"'{TEAL_PALE}'"}}},
                                     "max": {"color": {"Literal": {"Value": f"'{TEAL_MID}'"}}},
                                     "nullColoringStrategy": {"strategy": {"Literal": {"Value": "'asZero'"}}}}}}}
visual(P2, "pivotTable", 24, 112, 760, 322, q, objects={
    "subTotals": [{"properties": {"rowSubtotals": lit("false"), "columnSubtotals": lit("false")}}],
    "values": [{"properties": {"backColor": {"solid": {"color": {"expr": gradient}}}},
                "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": ref}}],
    "grid": [{"properties": {"gridVertical": lit("false"), "gridHorizontal": lit("false"), "rowPadding": lit("1D"),
                             "textSize": lit("9D")}}],
}, names={"cohort_retention.cohort_label": "First order", "cohort_retention.months_since_first": "Months later"},
   vc=vc_common("How many new customers come back",
                "Share of each 2010 group of new customers who ordered again, by months since first order"))
q = Q(); q.add("Category", "customers", "segment", active=True)
r1 = q.add("Y", "customers", "Share of revenue", measure=True)
r2 = q.add("Y", "customers", "Share of customers", measure=True)
q.sort("customers", "Share of revenue", measure=True)
objs = bar_objects([(r1, TEAL), (r2, GREY)], label_units=1)
objs["legend"] = [{"properties": {"show": lit("true"), "position": s("Top"), "fontSize": lit("9D")}}]
visual(P2, "clusteredBarChart", 796, 112, 460, 322, q, objects=objs,
       vc=vc_common("Revenue vs customers by segment",
                    "Champions: 25% of customers, 70% of revenue"))
q = Q(); q.add("Category", "cleaning_log", "step", active=True)
r1 = q.add("Y", "cleaning_log", "Rows kept", measure=True)
r2 = q.add("Y", "cleaning_log", "Rows removed", measure=True)
q.sort("cleaning_log", "step", desc=False)
objs = bar_objects([(r1, TEAL), (r2, GREY)], label_units=1000)
visual(P2, "barChart", 24, 446, 760, 246, q, objects=objs,
       vc=vc_common("Where the 1,067,371 raw rows went · teal kept, grey removed"))
textbox(P2, 796, 446, 460, 246, [
    [("Data", 11, INK, SEMI)],
    [("UCI Online Retail II: every invoice line from a UK online gift wholesaler, Dec 2009 – 9 Dec 2011.", 9, MUTED, BOOK)],
    [("Cleaned with SQL: duplicates, postage, fees and stock write-offs removed; returns netted off.", 9, MUTED, BOOK)],
    [("Amounts converted from British pounds at a fixed $1.58 per £1.", 9, MUTED, BOOK)],
    [("Customer charts cover registered customers only (guest orders have no ID).", 9, MUTED, BOOK)],
], bg=True)


def table(page, x, y, w, h, ent, cols, sort, title, sub=None, font=10, padding=5):
    """cols: [(column, header, width)]; sort: column to sort ascending."""
    q, names, widths = Q(), {}, []
    for col, head, width in cols:
        ref = q.add("Values", ent, col)
        names[ref] = head
        widths.append({"properties": {"value": lit(f"{width}D")}, "selector": {"metadata": ref}})
    q.sort(ent, sort, desc=False)
    visual(page, "tableEx", x, y, w, h, q, names=names, objects={
        "columnHeaders": [{"properties": {"fontColor": color(MUTED), "backColor": color(WHITE),
                                          "fontSize": lit("9D"), "wordWrap": lit("true")}}],
        "values": [{"properties": {"fontColor": color(INK), "fontSize": lit(f"{font}D"), "wordWrap": lit("true"),
                                   "backColorPrimary": color(WHITE), "backColorSecondary": color(WHITE)}}],
        "grid": [{"properties": {"gridVertical": lit("false"), "gridHorizontal": lit("true"),
                                 "gridHorizontalColor": color("#EEEEEE"), "rowPadding": lit(f"{padding}D")}}],
        "total": [{"properties": {"totals": lit("false")}}],
        "columnWidth": widths,
    }, vc=vc_common(title, sub))


def small_line(page, x, y, w, h, measure, title, sub, line_color):
    q = Q(); q.add("Category", "monthly_indicators", "month", active=True)
    q.add("Y", "monthly_indicators", measure, measure=True)
    visual(page, "lineChart", x, y, w, h, q, objects={
        "dataPoint": [{"properties": {"defaultColor": color(line_color)}}],
        "lineStyles": [{"properties": {"strokeWidth": lit("2D")}}],
        "valueAxis": [{"properties": {"showAxisTitle": lit("false"), "gridlineColor": color("#EEEEEE"),
                                      "fontSize": lit("8D")}}],
        "categoryAxis": [{"properties": {"showAxisTitle": lit("false"), "gridlineShow": lit("false"),
                                         "fontSize": lit("8D")}}],
    }, vc=vc_common(title, sub))


def card(page, x, y, w, h, ent, measure, size=26, label=True):
    q = Q(); q.add("Values", ent, measure, measure=True)
    visual(page, "card", x, y, w, h, q, objects={
        "labels": [{"properties": {"color": color(INK if size > 12 else MUTED), "fontSize": lit(f"{size}D"),
                                   "fontFamily": s(SEMI if size > 12 else BOOK), "labelDisplayUnits": lit("1D"),
                                   "wordWrap": lit("true")}}],
        "categoryLabels": [{"properties": {"show": lit("true" if label else "false"), "color": color(MUTED),
                                           "fontSize": lit("9D")}}],
    })


P3, P4 = "Early signals", "Number checks"
month_txt = f"  ·  {LATEST_MONTH.upper()}" if LATEST_MONTH else ""

# ---- page 3: leading indicators and commentary ----
header(P3, "EARLY SIGNALS" + month_txt, "What the leading indicators say about the months ahead",
       "These move before revenue does · compared with the same month a year earlier, because sales are seasonal")
table(P3, 24, 112, 450, 390, "indicator_scoreboard",
      [("indicator", "Indicator", 150), ("latest", "Latest month", 72), ("year_ago", "Year earlier", 76),
       ("change", "Change", 62), ("signal", "Signal", 56)], "indicator",
      "Scoreboard", "Latest full month vs the same month a year earlier", font=10, padding=2)
table(P3, 486, 112, 770, 346, "commentary", [("position", "#", 28), ("text", "Commentary", 700)], "position",
      "Commentary", "Drafted by Claude · every number checked against the data (see Number checks)", font=9, padding=2)
card(P3, 486, 462, 770, 40, "refresh_log", "Commentary source", size=9, label=False)
CHARTS = [
    ("New customers (month)", "New customers", "First order ever", TEAL),
    ("Returning customers (month)", "Returning", "Have ordered before", TEAL),
    ("Month-1 retention", "Month-1 retention", "Back after first month", TEAL),
    ("Customers gone quiet", "Gone quiet", "90 days without an order", CORAL),
    ("Order value (month)", "Avg order value", "Gross sales per order", TEAL),
    ("Return rate (month)", "Return rate", "Share of sales returned", CORAL),
]
for i, (m, title, sub, c) in enumerate(CHARTS):
    small_line(P3, 24 + i * 206, 512, 198, 180, m, title, sub, c)

# ---- page 4: every number in the commentary, checked ----
header(P4, "NUMBER CHECKS" + month_txt, "Every number in the commentary, checked against the data",
       "Each number is matched to a fact computed in SQL; every fact and monthly figure is recomputed "
       "separately in pandas")
for i, (m, label) in enumerate([("Numbers checked", ""), ("Numbers wrong", ""), ("Cells recomputed", ""),
                                ("Cells that disagree", "")]):
    card(P4, 24 + i * 310, 112, 298, 92, "refresh_log", m)
table(P4, 24, 216, 1232, 476, "commentary_checks",
      [("position", "Sentence #", 80), ("number_written", "Number written", 110),
       ("fact_label", "Fact it was matched to", 640), ("value_in_data", "Value from SQL", 120),
       ("value_recomputed", "Recomputed in pandas", 150), ("result", "Result", 80)], "position",
      "Number-by-number check", "Sentence # refers to the numbered commentary on Early signals · a sentence with "
      "any wrong number is sent back to Claude to fix, or dropped", font=9, padding=2)


def build_report():
    page_cfg = json.dumps({"objects": {
        "background": [{"properties": {"color": color(BG), "transparency": lit("0D")}}],
        "outspace": [{"properties": {"color": color(BG)}}]}})
    sections = [{"name": tag("page", p)[:20].replace("-", ""), "displayName": p, "displayOption": 1,
                 "width": 1280, "height": 720, "ordinal": i, "config": page_cfg, "filters": "[]",
                 "visualContainers": visuals[p]} for i, p in enumerate([P1, P2, P3, P4])]
    # Power BI needs a base theme file in the project; copy the newest one from the local install.
    # Power BI updates change the install folder, so fall back to the copy already in the project.
    saved = RP / "StaticResources" / "SharedResources" / "BaseThemes"
    found = sorted(BASE_THEMES.glob("CY*.json")) if BASE_THEMES.exists() else sorted(saved.glob("CY*.json"))
    if not found:
        raise SystemExit("No Power BI base theme found: install Power BI Desktop, or update BASE_THEMES.")
    base = found[-1]
    base_name = base.stem
    text = base.read_text(encoding="utf-8")
    for old in saved.glob("CY*.json"):
        old.unlink()
    write(saved / base.name, text)
    theme = {"name": "The 10% That Pays", "dataColors": [TEAL, CORAL, TEAL_MID, GREY, "#9FD3CB", "#F4A261", INK, MUTED],
             "background": WHITE, "foreground": INK, "tableAccent": TEAL,
             "textClasses": {"title": {"fontFace": SEMI, "color": INK}, "label": {"fontFace": BOOK, "color": "#4B5563"},
                             "callout": {"fontFace": SEMI, "color": INK}}}
    write(RP / "StaticResources" / "RegisteredResources" / "TenPercent.json", json.dumps(theme, indent=2))
    packages = [
        {"resourcePackage": {"name": "SharedResources", "type": 2, "disabled": False,
                             "items": [{"type": 202, "path": f"BaseThemes/{base_name}.json", "name": base_name}]}},
        {"resourcePackage": {"name": "RegisteredResources", "type": 1, "disabled": False,
                             "items": [{"type": 201, "path": "TenPercent.json", "name": "TenPercent.json"}]}},
    ]
    report = {"config": json.dumps({
        "version": "5.70", "activeSectionIndex": START_PAGE, "defaultDrillFilterOtherVisuals": True,
        "linguisticSchemaSyncVersion": 0,
        "themeCollection": {"baseTheme": {"name": base_name, "version": "5.70", "type": 2},
                            "customTheme": {"name": "TenPercent.json", "version": "5.70", "type": 1}}}),
        "layoutOptimization": 0, "resourcePackages": packages, "sections": sections, "filters": "[]"}
    shutil.rmtree(RP / "definition", ignore_errors=True)
    write(RP / "report.json", json.dumps(report, indent=2, ensure_ascii=False))
    write(RP / "definition.pbir", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/1.0.0/schema.json",
        "version": "4.0", "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}}, indent=2))
    write(RP / ".platform", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": tag("report")}}, indent=2))
    write(OUT / f"{NAME}.pbip", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/pbip/pbipProperties/1.0.0/schema.json",
        "version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
        "settings": {"enableAutoRecovery": True}}, indent=2))
    write(OUT / ".gitignore", "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n")


build_model()
build_report()
print("wrote", OUT / f"{NAME}.pbip", "|", sum(len(v) for v in visuals.values()), "visuals on", len(visuals), "pages")
