"""Build "The 10% That Pays.twbx" for Tableau Public.

Run clean_retail.py first. This script reads tableau_build/schema.json and the four .hyper
extracts it wrote, describes each table as a Tableau data source (CSV connection + packaged
extract, the same shape Tableau itself saves), adds calculated fields, seven sheets and a
dashboard, and zips everything into a packaged workbook.

    python -I build_workbook.py
"""
import datetime
import json
import random
import string
import uuid
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr, escape

HERE = Path(__file__).resolve().parent
BUILD = HERE / "tableau_build"
CSV_DIR = (HERE / "tableau_data").as_posix()
OUT = HERE / "The 10% That Pays.twbx"
DASH = "The 10% That Pays"
SCHEMA = json.loads((BUILD / "schema.json").read_text(encoding="utf-8"))

TITLE = "The top 10% of customers bring in 63% of revenue"
SUBTITLE = "UK online gift wholesaler · only about 1 in 5 new customers orders again the next month"
EYEBROW = "ONLINE RETAIL  ·  DEC 2009 – DEC 2011"
ABOUT = [
    ("Data  ", True),
    ("UCI Online Retail II: every invoice line from a UK online gift wholesaler, Dec 2009 – 9 Dec 2011.", False),
    ("Cleaned with SQL in Tableau's Hyper engine: duplicates, postage, fees and write-offs removed; returns netted off.", False),
    ("Amounts in US dollars, converted from British pounds at a fixed $1.58 per £1. "
     "Customer charts cover registered customers only.", False),
]

# Light editorial theme: warm off-white page, white cards without borders, one teal accent, coral for "at risk".
ACCENT, TEAL_MID, TEAL_LIGHT, TEAL_PALE = "#0f766e", "#4fa89d", "#9fd3cb", "#e3f2ef"
CORAL, GREY, GREY_LIGHT = "#e76f51", "#cfd4dc", "#e5e7eb"
INK, MUTED, BG, CARD = "#111827", "#6b7280", "#f5f4f0", "#ffffff"
SEMI, BOOK = "Tableau Semibold", "Tableau Book"
USD = 'c"$"#,##0;-"$"#,##0'
USD2 = 'c"$"#,##0.00;-"$"#,##0.00'
USDM = 'c"$"#,##0.0"M";-"$"#,##0.0"M"'
USDK = 'c"$"#,##0"K";-"$"#,##0"K"'

# Integer columns that are labels or IDs, not quantities to add up.
INT_DIMS = {"customer_id", "months_since_first", "product_rank", "intl_country_rank", "step_order",
            "invoice_hour", "r_score", "f_score", "m_score"}
REMOTE = {"integer": 20, "real": 5, "string": 129, "date": 133, "datetime": 135}


def uid():
    return "{" + str(uuid.uuid4()).upper() + "}"


def rid(n=28):
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=n))


M, D = ("measure", "quantitative"), ("dimension", "nominal")


class DS:
    """One table = one Tableau data source: CSV connection with its packaged .hyper extract."""

    def __init__(self, table, caption):
        self.table, self.caption = table, caption
        self.name, self.conn = f"federated.{rid()}", f"textscan.{rid()}"
        self.obj = f"{table}.csv_{uuid.uuid4().hex.upper()}"
        self.cols = dict(SCHEMA[table])
        self.order = [c for c, _ in SCHEMA[table]]
        self.calcs, self.formats, self.palettes, self.insts = {}, {}, [], {}
        self.captions, self.seq_palettes = {}, []

    def ref(self, inst):
        return f"[{self.name}].[{inst}]"

    def meta(self, c):
        t = self.cols[c]
        if t == "string":
            role = D
        elif t in ("date", "datetime"):
            role = ("dimension", "ordinal")
        elif c in INT_DIMS:
            role = ("dimension", "ordinal")
        else:
            role = M
        return self.captions.get(c, c.replace("_", " ").title()), t, role

    def raw_xml(self, c, indent):
        cap, t, (role, typ) = self.meta(c)
        fmt = f"default-format={quoteattr(self.formats[c])} " if c in self.formats else ""
        return (f"{indent}<column caption={quoteattr(cap)} datatype='{t}' {fmt}name='[{c}]' "
                f"role='{role}' type='{typ}' />")

    def calc_xml(self, cid, indent):
        cap, f, d, (role, typ), fmt = self.calcs[cid]
        fa = f"default-format={quoteattr(fmt)} " if fmt else ""
        return (f"{indent}<column caption={quoteattr(cap)} datatype='{d}' {fa}name='[{cid}]' role='{role}' type='{typ}'>\n"
                f"{indent}  <calculation class='tableau' formula={quoteattr(f)} />\n{indent}</column>")

    def _records(self, parent, extract):
        out = []
        for i, c in enumerate(self.order):
            t = self.cols[c]
            agg = "Count" if t == "string" else ("Year" if t in ("date", "datetime") else "Sum")
            extra = ""
            if t == "string":
                extra = ("" if extract else "            <scale>1</scale>\n            <width>1073741823</width>\n")
            coll = "            <collation flag='0' name='LEN_RUS' />\n" if t == "string" else ""
            fam = f"            <family>{self.table}.csv</family>\n" if extract else ""
            out.append(f"""          <metadata-record class='column'>
            <remote-name>{c}</remote-name>
            <remote-type>{REMOTE[t]}</remote-type>
            <local-name>[{c}]</local-name>
            <parent-name>[{parent}]</parent-name>
            <remote-alias>{c}</remote-alias>
            <ordinal>{i}</ordinal>
{fam}            <local-type>{t}</local-type>
            <aggregation>{agg}</aggregation>
{extra}            <contains-null>true</contains-null>
{coll}            <object-id>[{self.obj}]</object-id>
          </metadata-record>""")
        return "\n".join(out)

    def xml(self):
        t, csv = self.table, f"{self.table}.csv"
        cols = "\n".join(f"            <column datatype='{self.cols[c]}' name='{c}' ordinal='{i}' />"
                         for i, c in enumerate(self.order))
        relation = (f"<relation connection='{self.conn}' name='{csv}' table='[{t}#csv]' type='table'>\n"
                    f"          <columns character-set='UTF-8' header='yes' locale='en_US' separator=','>\n{cols}\n"
                    "          </columns>\n        </relation>")
        cap_rec = f"""          <metadata-record class='capability'>
            <remote-name />
            <remote-type>0</remote-type>
            <parent-name>[{csv}]</parent-name>
            <remote-alias />
            <aggregation>Count</aggregation>
            <contains-null>true</contains-null>
            <attributes>
              <attribute datatype='string' name='character-set'>&quot;UTF-8&quot;</attribute>
              <attribute datatype='string' name='collation'>&quot;en_US&quot;</attribute>
              <attribute datatype='string' name='field-delimiter'>&quot;,&quot;</attribute>
              <attribute datatype='string' name='header-row'>&quot;true&quot;</attribute>
              <attribute datatype='string' name='locale'>&quot;en_US&quot;</attribute>
              <attribute datatype='string' name='single-char'>&quot;&quot;</attribute>
            </attributes>
          </metadata-record>"""
        columns = "\n".join(
            [f"      <column caption='{csv}' datatype='table' name='[__tableau_internal_object_id__].[{self.obj}]' role='measure' type='quantitative' />"]
            + [self.raw_xml(c, "      ") for c in sorted(self.order)]
            + [self.calc_xml(c, "      ") for c in self.calcs]
            + [f"      <column-instance column='[{c}]' derivation='{d}' name='[{n}]' pivot='key' type='{ty}' />"
               for n, (c, d, ty) in self.insts.items()])
        now = datetime.datetime.now().strftime("%m/%d/%Y %I:%M:%S %p")
        return f"""    <datasource caption={quoteattr(self.caption)} inline='true' name='{self.name}' version='18.1'>
      <connection class='federated'>
        <named-connections>
          <named-connection caption='{t}' name='{self.conn}'>
            <connection class='textscan' directory='{CSV_DIR}' filename='{csv}' password='' server='' />
          </named-connection>
        </named-connections>
        {relation}
        <metadata-records>
{cap_rec}
{self._records(csv, False)}
        </metadata-records>
      </connection>
      <aliases enabled='yes' />
{columns}
      <extract count='-1' enabled='true' object-id='' units='records' user-specific='false'>
        <connection access_mode='readonly' author-locale='en_US' class='hyper' dbname='Data/Extracts/{t}.hyper' default-settings='hyper' schema='Extract' sslmode='' tablename='Extract' update-time='{now}' username='tableau_internal_user'>
          <relation name='Extract' table='[Extract].[Extract]' type='table' />
          <metadata-records>
{self._records("Extract", True)}
          </metadata-records>
        </connection>
      </extract>
      <layout dim-ordering='alphabetic' measure-ordering='alphabetic' show-structure='true' />
{self.palette_xml()}      <semantic-values>
        <semantic-value key='[Country].[Name]' value='&quot;United Kingdom&quot;' />
      </semantic-values>
      <object-graph>
        <objects>
          <object caption='{csv}' id='{self.obj}'>
            <properties context=''>
              {relation}
            </properties>
            <properties context='extract'>
              <relation name='Extract' table='[Extract].[Extract]' type='table' />
            </properties>
          </object>
        </objects>
      </object-graph>
    </datasource>"""

    def palette(self, inst_name, column, deriv, typ, mapping):
        self.insts[inst_name] = (column, deriv, typ)
        self.palettes.append((inst_name, mapping))

    def seq_palette(self, inst_name, column, deriv, colors):
        self.insts[inst_name] = (column, deriv, "quantitative")
        self.seq_palettes.append((inst_name, colors))

    def palette_xml(self):
        if not self.palettes and not self.seq_palettes:
            return ""
        rules = []
        for inst_name, colors in self.seq_palettes:
            cs = "\n".join(f"            <color>{c}</color>" for c in colors)
            rules.append(f"        <encoding attr='color' field='[{inst_name}]' type='interpolated'>\n"
                         f"          <color-palette custom='true' name='' type='ordered-sequential'>\n{cs}\n"
                         "          </color-palette>\n        </encoding>")
        for inst_name, mapping in self.palettes:
            maps = "\n".join(f"            <map to='{c}'>\n              <bucket>&quot;{escape(v)}&quot;</bucket>\n            </map>"
                             for v, c in mapping)
            rules.append(f"        <encoding attr='color' field='[{inst_name}]' type='palette'>\n{maps}\n        </encoding>")
        return ("      <style>\n        <style-rule element='mark'>\n" + "\n".join(rules)
                + "\n        </style-rule>\n      </style>\n")


# ---- data sources and calculated fields ---------------------------------------
sales = DS("sales_lines", "Sales lines")
sales.formats.update({"revenue": USD2, "unit_price": USD2})
sales.calcs.update({
    # KPI captions sort alphabetically into the order they appear.
    "Calculation_aov": ("Avg order value",
                        "SUM(IF [line_type] = 'Sale' THEN [revenue] END) / COUNTD(IF [line_type] = 'Sale' THEN [invoice] END)",
                        "real", M, USD),
    "Calculation_cust": ("Customers", "COUNTD(IF [line_type] = 'Sale' THEN [customer_id] END)", "integer", M, "n#,##0"),
    "Calculation_netm": ("Net revenue", "SUM([revenue]) / 1000000", "real", M, USDM),
    "Calculation_net": ("Net revenue ($)", "SUM([revenue])", "real", M, USD),
    "Calculation_netk": ("Net revenue ($K)", "SUM([revenue]) / 1000", "real", M, USDK),
    "Calculation_ord": ("Orders", "COUNTD(IF [line_type] = 'Sale' THEN [invoice] END)", "integer", M, "n#,##0"),
    "Calculation_ret": ("Return rate",
                        "-SUM(IF [line_type] = 'Return' THEN [revenue] END) / SUM(IF [line_type] = 'Sale' THEN [revenue] END)",
                        "real", M, "p0.0%"),
    "Calculation_full": ("Full month", "[invoice_date] < #2011-12-01#", "boolean", D, None),
    "Calculation_top10": ("Top 10 product", "[product_rank] <= 10", "boolean", D, None),
    "Calculation_top12": ("Top 10 market outside UK", "[intl_country_rank] <= 10", "boolean", D, None),
})

custs = DS("customers", "Customers")
custs.formats.update({c: USD for c in ("gross_revenue", "returned_value", "net_revenue")} | {"avg_order_value": USD2})
custs.calcs.update({
    "Calculation_pcrev": ("% of revenue", "SUM([net_revenue]) / MIN({FIXED : SUM([net_revenue])})", "real", M, "p0%"),
    "Calculation_seglabel": ("Segment label",
                             "STR(INT(ROUND(100 * SUM([net_revenue]) / MIN({FIXED : SUM([net_revenue])})))) + '%  ·  '"
                             " + STR(INT(ROUND(100 * COUNT([customer_id]) / MIN({FIXED : COUNT([customer_id])})))) + '%'",
                             "string", ("measure", "nominal"), None),
})

cohorts = DS("cohort_retention", "Cohort retention")
cohorts.formats.update({"retention_rate": "p0%"})
cohorts.captions.update({"months_since_first": "Months after first order", "cohort_label": "First order"})

cohorts.calcs.update({
    "Calculation_win": ("2010 cohorts, months 1-12",
                        "[cohort_month] >= #2010-01-01# AND [cohort_month] <= #2010-12-01# "
                        "AND [months_since_first] >= 1 AND [months_since_first] <= 12",
                        "boolean", D, None),
})

clog = DS("cleaning_log", "Cleaning log")
clog.formats.update({"rows_affected": "n#,##0"})
clog.calcs.update({"Calculation_notin": ("Not input row", "[action] <> 'Input'", "boolean", D, None)})

ALL_DS = [sales, custs, cohorts, clog]

SEGMENT_COLORS = [("Champions", ACCENT), ("Loyal", TEAL_MID), ("At risk", CORAL), ("New / recent", TEAL_LIGHT),
                  ("Needs attention", GREY), ("Lost / hibernating", GREY_LIGHT)]
custs.palette("none:segment:nk", "segment", "None", "nominal", SEGMENT_COLORS)
clog.palette("none:action:nk", "action", "None", "nominal", [("Kept", ACCENT), ("Removed", GREY)])

# ---- sheets ---------------------------------------------------------------------
BASE_RULES = (
    "          <style-rule element='gridline'>\n            <format attr='line-visibility' value='off' />\n          </style-rule>\n"
    "          <style-rule element='zeroline'>\n            <format attr='line-visibility' value='off' />\n          </style-rule>\n"
    "          <style-rule element='axis'>\n            <format attr='color' value='#9ca3af' />\n"
    "            <format attr='font-size' value='8' />\n          </style-rule>\n"
    "          <style-rule element='header'>\n            <format attr='color' value='#4b5563' />\n"
    "            <format attr='font-size' value='9' />\n          </style-rule>\n"
    "          <style-rule element='label'>\n            <format attr='color' value='#4b5563' />\n"
    "            <format attr='font-size' value='8' />\n          </style-rule>\n"
    "          <style-rule element='worksheet'>\n            <format attr='display-field-labels' scope='rows' value='false' />\n          </style-rule>\n"
)
SHARED_FILTER_GROUP = 1  # the dashboard's Market drop-down


def pane_style(labels, mark_color):
    fmts = []
    if labels:
        fmts.append("                <format attr='mark-labels-show' value='true' />")
    if mark_color:
        fmts.append(f"                <format attr='mark-color' value='{mark_color}' />")
    if not fmts:
        return ""
    return ("            <style>\n              <style-rule element='mark'>\n" + "\n".join(fmts)
            + "\n              </style-rule>\n            </style>\n")


def header_width(field, w):
    return f"          <style-rule element='header'>\n            <format attr='width' field='{field}' value='{w}' />\n          </style-rule>\n"


def header_height(field, h):
    return f"          <style-rule element='header'>\n            <format attr='height' field='{field}' value='{h}' />\n          </style-rule>\n"


def cell_size(w, h):
    wf = f"            <format attr='width' value='{w}' />\n" if w else ""
    return (f"          <style-rule element='cell'>\n{wf}"
            f"            <format attr='height' value='{h}' />\n          </style-rule>\n")


def no_axis_title(field, scope):
    return ("          <style-rule element='axis'>\n"
            f"            <format attr='title' class='0' field='{field}' scope='{scope}' value='' />\n"
            "          </style-rule>\n")


def cell_width(w):
    return f"          <style-rule element='cell'>\n            <format attr='width' value='{w}' />\n          </style-rule>\n"


def hide_axis(field):
    return ("          <style-rule element='axis'>\n"
            f"            <format attr='display' class='0' field='{field}' scope='cols' value='false' />\n"
            "          </style-rule>\n")


class Sheet:
    def __init__(self, ds, name, title=None, sub=None, market_filter=False, kpi=False):
        self.ds, self.name, self.title, self.sub, self.kpi = ds, name, title, sub or [], kpi
        self.cols, self.calcs, self.insts, self.inst_names = [], [], [], set()
        self.filters, self.slices, self.table_rules = [], [], []
        if market_filter:
            self.raw("market")
            iname = "none:market:nk"
            self.inst("market", "None", iname, "nominal")
            self.filters.append(
                f"          <filter class='categorical' column='{ds.ref(iname)}' filter-group='{SHARED_FILTER_GROUP}'>\n"
                f"            <groupfilter function='level-members' level='[{iname}]' user:ui-enumeration='all' user:ui-marker='enumerate' />\n"
                "          </filter>\n")
            self.slices.append(ds.ref(iname))

    def raw(self, *names):
        for n in names:
            if n not in self.cols:
                self.cols.append(n)
        return self

    def calc(self, *cids):
        for c in cids:
            if c not in self.calcs:
                self.calcs.append(c)
        return self

    def inst(self, column, deriv, name, typ):
        if name not in self.inst_names:
            self.inst_names.add(name)
            self.insts.append(f"            <column-instance column='[{column}]' derivation='{deriv}' name='[{name}]' pivot='key' type='{typ}' />")
        return self.ds.ref(name)

    def true_filter(self, cid):
        """Keep rows where a boolean calculated field is true."""
        self.calc(cid)
        inst = self.inst(cid, "None", f"none:{cid}:nk", "nominal")
        self.filters.append(f"          <filter class='categorical' column='{inst}'>\n"
                            f"            <groupfilter function='member' level='[none:{cid}:nk]' member='true' "
                            "user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate' />\n"
                            "          </filter>\n")
        self.slices.append(inst)

    def measure_values(self, cids):
        self.calc(*cids)
        insts = [self.inst(c, "User", f"usr:{c}:qk", "quantitative") for c in cids]
        mn = self.ds.ref(":Measure Names")
        mem = "\n".join(f"              <groupfilter function='member' level='[:Measure Names]' member={quoteattr(chr(34) + i + chr(34))} />"
                        for i in insts)
        self.filters.append(f"          <filter class='categorical' column='{mn}'>\n"
                            f"            <groupfilter function='union' user:op='manual'>\n{mem}\n            </groupfilter>\n"
                            "          </filter>\n")
        self.slices.append(mn)
        return mn, self.ds.ref("Multiple Values")

    def xml(self, rows="", cols="", mark="Bar", enc=(), sort="", labels=True, cell_font=None, mark_color=None):
        ds = self.ds
        # The dependency list needs every raw column the calcs use, so include them all.
        for c in ds.order:
            self.raw(c)
        deps = "\n".join([ds.raw_xml(c, "            ") for c in self.cols]
                         + [ds.calc_xml(c, "            ") for c in self.calcs] + self.insts)
        title = ""
        if self.title:
            if self.kpi:
                runs = [f"            <run fontcolor='{MUTED}' fontname='{SEMI}' fontsize='9'>{escape(self.title.upper())}</run>"]
            else:
                runs = [f"            <run fontcolor='{INK}' fontname='{SEMI}' fontsize='13'>{escape(self.title)}</run>"]
            if self.sub:
                runs.append("            <run>Æ&#10;</run>")
                runs += [f"            <run fontcolor='{c}' fontname='{BOOK}' fontsize='9'>{escape(t)}</run>" for t, c in self.sub]
            title = ("      <layout-options>\n        <title>\n          <formatted-text>\n"
                     + "\n".join(runs) + "\n          </formatted-text>\n        </title>\n      </layout-options>\n")
        rules = BASE_RULES + "".join(self.table_rules)
        if cell_font:
            rules += ("          <style-rule element='cell'>\n"
                      f"            <format attr='font-size' value='{cell_font}' />\n"
                      f"            <format attr='font-family' value='{SEMI}' />\n"
                      f"            <format attr='color' value='{INK}' />\n"
                      "            <format attr='text-align' value='left' />\n"
                      "          </style-rule>\n")
        encx = ""
        if enc:
            encx = "            <encodings>\n" + "\n".join(f"              <{k} column='{v}' />" for k, v in enc) + "\n            </encodings>\n"
        slices = ""
        if self.slices:
            slices = "          <slices>\n" + "\n".join(f"            <column>{c}</column>" for c in self.slices) + "\n          </slices>\n"
        return f"""    <worksheet name={quoteattr(self.name)}>
{title}      <table>
        <view>
          <datasources>
            <datasource caption={quoteattr(ds.caption)} name='{ds.name}' />
          </datasources>
          <datasource-dependencies datasource='{ds.name}'>
{deps}
          </datasource-dependencies>
{''.join(self.filters)}{sort}{slices}          <aggregation value='true' />
        </view>
        <style>
{rules}        </style>
        <panes>
          <pane selection-relaxation-option='selection-relaxation-allow'>
            <view>
              <breakdown value='auto' />
            </view>
            <mark class='{mark}' />
{encx}{pane_style(labels, mark_color)}          </pane>
        </panes>
        {f"<rows>{rows}</rows>" if rows else "<rows />"}
        {f"<cols>{cols}</cols>" if cols else "<cols />"}
      </table>
      <simple-id uuid='{uid()}' />
    </worksheet>"""


def sort_by(field, using, direction="DESC"):
    return f"          <sort class='computed' column='{field}' direction='{direction}' using='{using}' />\n"


sheets = {}

# 1. KPI cards, one sheet each
KPIS = [("KPI revenue", "Net revenue", "Calculation_netm"), ("KPI orders", "Orders", "Calculation_ord"),
        ("KPI customers", "Customers", "Calculation_cust"), ("KPI aov", "Avg order value", "Calculation_aov"),
        ("KPI returns", "Return rate", "Calculation_ret")]
for sheet_name, label, cid in KPIS:
    s = Sheet(sales, sheet_name, label, market_filter=True, kpi=True)
    s.calc(cid)
    v = s.inst(cid, "User", f"usr:{cid}:qk", "quantitative")
    sheets[s.name] = s.xml(mark="Text", enc=[("text", v)], labels=False, cell_font=20)

# 2. Monthly net revenue
s = Sheet(sales, "Monthly revenue", "Net revenue by month",
          [("Sales build through autumn and peak every November. Dec 2011 left out (data ends 9 Dec)", MUTED)],
          market_filter=True)
s.true_filter("Calculation_full")
s.calc("Calculation_netk")
month = s.inst("invoice_date", "Month-Trunc", "tmn:invoice_date:qk", "quantitative")
net = s.inst("Calculation_netk", "User", "usr:Calculation_netk:qk", "quantitative")
s.table_rules.append(no_axis_title(month, "cols"))
s.table_rules.append(no_axis_title(net, "rows"))
sheets[s.name] = s.xml(rows=net, cols=month, mark="Line", labels=False, mark_color=ACCENT)

# 3. Customer segments
s = Sheet(custs, "Customer segments", "Share of revenue by customer segment",
          [("25% of customers (Champions) bring in 70% of revenue  ·  label: % of revenue · % of customers", MUTED)])
s.calc("Calculation_pcrev", "Calculation_seglabel")
seg = s.inst("segment", "None", "none:segment:nk", "nominal")
pc = s.inst("Calculation_pcrev", "User", "usr:Calculation_pcrev:qk", "quantitative")
lab = s.inst("Calculation_seglabel", "User", "usr:Calculation_seglabel:nk", "nominal")
s.table_rules.append(header_width(seg, 165))
s.table_rules.append(cell_size(None, 32))
s.table_rules.append(hide_axis(pc))
sheets[s.name] = s.xml(rows=seg, cols=pc, enc=[("color", seg), ("text", lab)], sort=sort_by(seg, pc))

# 4. Cohort retention heatmap
s = Sheet(cohorts, "Cohort retention", "How many new customers come back",
          [("Share of each 2010 group of new customers who ordered again, by months since their first order", MUTED)])
s.true_filter("Calculation_win")
coh = s.inst("cohort_label", "None", "none:cohort_label:nk", "nominal")
mo = s.inst("months_since_first", "None", "none:months_since_first:ok", "ordinal")
ret = s.inst("retention_rate", "Avg", "avg:retention_rate:qk", "quantitative")
s.table_rules.append(cell_size(62, 25))
HEAT = ["#eef7f5", "#9fd3cb", ACCENT, "#0b4f4a"]
s.table_rules.append(
    "          <style-rule element='mark'>\n"
    f"            <encoding attr='color' field='{ret}' type='interpolated'>\n"
    "              <color-palette custom='true' name='' type='ordered-sequential'>\n"
    + "".join(f"                <color>{c}</color>\n" for c in HEAT)
    + "              </color-palette>\n            </encoding>\n          </style-rule>\n")
sheets[s.name] = s.xml(rows=coh, cols=mo, mark="Square", enc=[("color", ret), ("text", ret)])

# 5. Top products
s = Sheet(sales, "Top products", "Top 10 products by net revenue", [("All markets, returns deducted", MUTED)])
s.true_filter("Calculation_top10")
s.calc("Calculation_net")
prod = s.inst("product", "None", "none:product:nk", "nominal")
net = s.inst("Calculation_net", "User", "usr:Calculation_net:qk", "quantitative")
s.table_rules.append(header_width(prod, 300))
s.table_rules.append(cell_size(None, 29))
s.table_rules.append(hide_axis(net))
sheets[s.name] = s.xml(rows=prod, cols=net, enc=[("text", net)], sort=sort_by(prod, net), mark_color=ACCENT)

# 6. International markets
s = Sheet(sales, "International markets", "Top 10 markets outside the UK",
          [("The UK alone is 85% of net revenue", MUTED)])
s.true_filter("Calculation_top12")
s.calc("Calculation_net")
ctry = s.inst("country", "None", "none:country:nk", "nominal")
net = s.inst("Calculation_net", "User", "usr:Calculation_net:qk", "quantitative")
s.table_rules.append(header_width(ctry, 130))
s.table_rules.append(cell_size(None, 25))
s.table_rules.append(hide_axis(net))
sheets[s.name] = s.xml(rows=ctry, cols=net, enc=[("text", net)], sort=sort_by(ctry, net), mark_color=TEAL_MID)

# 7. Cleaning log
s = Sheet(clog, "Data cleaning", "Where the 1,067,371 raw rows went",
          [("■ Kept  ", ACCENT), ("■ Removed   ", GREY), ("Cleaned with SQL", MUTED)])
s.true_filter("Calculation_notin")
step = s.inst("step", "None", "none:step:nk", "nominal")
rows_ = s.inst("rows_affected", "Sum", "sum:rows_affected:qk", "quantitative")
order = s.inst("step_order", "Sum", "sum:step_order:qk", "quantitative")
act = s.inst("action", "None", "none:action:nk", "nominal")
s.table_rules.append(header_width(step, 190))
s.table_rules.append(cell_size(None, 27))
s.table_rules.append(hide_axis(rows_))
sheets[s.name] = s.xml(rows=step, cols=rows_, enc=[("color", act), ("text", rows_)],
                       sort=sort_by(step, order, "ASC"))

# ---- dashboard ------------------------------------------------------------------
_ids = iter(range(10, 500))


def nid():
    return next(_ids)


W, H = 1200, 2064  # header 160 + KPIs 132 + line 330 + cohort 480 + 2 rows 820 + data note 142


def X(px):
    return round(px * 100000 / W)


def Y(px):
    return round(px * 100000 / H)


def run(text, size=10, bold=False, color="#333333", newline=False, font=BOOK):
    b = " bold='true'" if bold else ""
    nl = "&#10;" if newline else ""
    return f"<run{b} fontcolor='{color}' fontname='{font}' fontsize='{size}'>{escape(text)}{nl}</run>"


def zstyle(bg=None, border=False, margin=0, padding=0):
    f = []
    if border:
        f += ["<format attr='border-color' value='#e3e6ea' />", "<format attr='border-style' value='solid' />",
              "<format attr='border-width' value='1' />"]
    if margin:
        f.append(f"<format attr='margin' value='{margin}' />")
    if padding:
        f.append(f"<format attr='padding' value='{padding}' />")
    if bg:
        f.append(f"<format attr='background-color' value='{bg}' />")
    return f"<zone-style>{''.join(f)}</zone-style>" if f else ""


def card(name, x, y, w, h, title=True, fixed=False):
    fx = f" fixed-size='{h}' is-fixed='true'" if fixed else ""
    nt = "" if title else " show-title='false'"
    return (f"<zone{fx} h='{Y(h)}' id='{nid()}' name={quoteattr(name)}{nt} w='{X(w)}' x='{X(x)}' y='{Y(y)}'>"
            + zstyle(CARD, False, 8, 16) + "</zone>")


def box(param, x, y, w, h, kids, st="", fixed=False):
    fx = f" fixed-size='{h}' is-fixed='true'" if fixed else ""
    return (f"<zone{fx} h='{Y(h)}' id='{nid()}' param='{param}' type-v2='layout-flow' w='{X(w)}' x='{X(x)}' y='{Y(y)}'>"
            + "".join(kids) + st + "</zone>")


def textz(runs, x, y, w, h, st=""):
    return (f"<zone h='{Y(h)}' id='{nid()}' type-v2='text' w='{X(w)}' x='{X(x)}' y='{Y(y)}'>"
            f"<formatted-text>{''.join(runs)}</formatted-text>{st}</zone>")


def filt(x, y, w, h):
    return (f"<zone h='{Y(h)}' id='{nid()}' mode='checkdropdown' name='KPI revenue' "
            f"param='{sales.ref('none:market:nk')}' type-v2='filter' values='relevant' w='{X(w)}' x='{X(x)}' y='{Y(y)}'>"
            + zstyle(None, False, 8, 4) + "</zone>")


rows = []
y = 0
rows.append(box("horz", 0, y, W, 160, fixed=True, kids=[
    textz([run(EYEBROW, 9, True, ACCENT, newline=True, font=SEMI),
           run(TITLE, 19, False, INK, newline=True, font=SEMI),
           run(SUBTITLE, 11, False, MUTED)], 0, y, 960, 160, zstyle(None, False, 8, 14)),
    filt(960, y, 240, 160),
]))
y += 160
rows.append(box("horz", 0, y, W, 132, fixed=True,
                kids=[card(n, i * 240, y, 240, 132) for i, (n, _, _) in enumerate(KPIS)]))
y += 132
rows.append(card("Monthly revenue", 0, y, W, 330, fixed=True))
y += 330
rows.append(card("Cohort retention", 0, y, W, 480, fixed=True))
y += 480
rows.append(box("horz", 0, y, W, 420, fixed=True, kids=[
    card("Customer segments", 0, y, 560, 420),
    card("Top products", 560, y, 640, 420),
]))
y += 420
rows.append(box("horz", 0, y, W, 400, fixed=True, kids=[
    card("International markets", 0, y, 560, 400),
    card("Data cleaning", 560, y, 640, 400),
]))
y += 400
about_runs = [run(t, 9, False, INK if b else MUTED, newline=(0 < i < len(ABOUT) - 1), font=SEMI if b else BOOK)
              for i, (t, b) in enumerate(ABOUT)]
rows.append(box("horz", 0, y, W, H - y, fixed=True,
                kids=[textz(about_runs, 0, y, W, H - y, zstyle(None, False, 8, 14))]))

dashboard_xml = f"""  <dashboards>
    <dashboard name={quoteattr(DASH)}>
      <style />
      <size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed' />
      <zones>
        <zone h='100000' id='4' type-v2='layout-basic' w='100000' x='0' y='0'>
          {box("vert", 0, 0, W, H, rows, zstyle(BG, False, 0, 12))}
        </zone>
      </zones>
      <simple-id uuid='{uid()}' />
    </dashboard>
  </dashboards>
"""

CARDS = """      <cards>
        <edge name='left'>
          <strip size='160'>
            <card type='pages' />
            <card type='filters' />
            <card type='marks' />
          </strip>
        </edge>
        <edge name='top'>
          <strip size='2147483647'>
            <card type='columns' />
          </strip>
          <strip size='2147483647'>
            <card type='rows' />
          </strip>
          <strip size='30'>
            <card type='title' />
          </strip>
        </edge>
      </cards>"""
wins = [f"    <window class='worksheet' name={quoteattr(n)}>\n{CARDS}\n      <simple-id uuid='{uid()}' />\n    </window>"
        for n in sheets]
vps = "\n".join(f"        <viewpoint name={quoteattr(n)}>\n          <zoom type='entire-view' />\n        </viewpoint>"
                if n.startswith("KPI") else f"        <viewpoint name={quoteattr(n)} />" for n in sheets)
wins.append(f"    <window class='dashboard' maximized='true' name={quoteattr(DASH)}>\n      <viewpoints>\n{vps}\n"
            f"      </viewpoints>\n      <active id='-1' />\n      <simple-id uuid='{uid()}' />\n    </window>")

twb = f"""<?xml version='1.0' encoding='utf-8' ?>

<!-- build 20263.26.1120.1648                               -->
<workbook original-version='18.1' source-build='2026.3.2 (20263.26.1120.1648)' source-platform='win' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>
  <document-format-change-manifest>
    <AnimationOnByDefault />
    <MarkAnimation />
    <ObjectModelEncapsulateLegacy />
    <ObjectModelExtractV2 />
    <ObjectModelTableType />
    <SchemaViewerObjectModel />
    <SheetIdentifierTracking />
    <VConnDownstreamExtractsWithWarnings />
    <WindowsPersistSimpleIdentifiers />
  </document-format-change-manifest>
  <preferences>
    <preference name='ui.encoding.shelf.height' value='24' />
    <preference name='ui.shelf.height' value='26' />
  </preferences>
  <datasources>
{chr(10).join(d.xml() for d in ALL_DS)}
  </datasources>
  <worksheets>
{chr(10).join(sheets.values())}
  </worksheets>
{dashboard_xml}  <windows source-height='44'>
{chr(10).join(wins)}
  </windows>
</workbook>
"""

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr(f"{DASH}.twb", twb.replace("\n", "\r\n"))
    for d in ALL_DS:
        z.write(BUILD / f"{d.table}.hyper", f"Data/Extracts/{d.table}.hyper")
(BUILD / "last_build.twb").write_text(twb, encoding="utf-8")
print("wrote", OUT, "sheets:", len(sheets))
