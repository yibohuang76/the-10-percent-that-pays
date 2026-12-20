"""Monthly commentary for "The 10% That Pays", drafted by Claude, with every number checked against the data.

    python -I commentary.py                 # draft with the Claude API (needs `ant auth login` or ANTHROPIC_API_KEY)
    python -I commentary.py --facts         # print the facts for the latest month and stop
    python -I commentary.py --draft FILE    # check a draft written elsewhere (same JSON shape the API returns)

Run after clean_retail.py, which writes tableau_data/monthly_indicators.csv from SQL.

Checks, in order:
  1. Every monthly indicator cell from SQL is recomputed independently in pandas from sales_lines.csv.
  2. Facts for the latest full month (values, year-ago values, changes) are derived from the SQL table
     and again from the pandas table, and must agree.
  3. Every number in the draft must be claimed against a named fact, match that fact at the precision
     written, and say the right direction (up/down). Sentences that fail are sent back to Claude to fix;
     any still failing after the last attempt are dropped.

Writes to tableau_data/: commentary.csv, commentary_checks.csv, indicator_scoreboard.csv, refresh_log.csv.
"""
import argparse
import datetime as dt
import json
import math
import re
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DATA = HERE / "tableau_data"
MODEL = "claude-opus-5-5"
MAX_ATTEMPTS = 3
GAP_DAYS = 90  # "gone quiet" threshold; must match sql/04_indicators.sql

METRICS = ["net_revenue", "gross_sales", "orders", "avg_order_value", "return_rate", "active_customers",
           "new_customers", "returning_customers", "m1_retention", "lapsed_customers"]


# ---- 1. independent recompute ------------------------------------------------------
def recompute_indicators(months):
    s = pd.read_csv(DATA / "sales_lines.csv", usecols=["invoice", "invoice_date", "line_type", "revenue", "customer_id"],
                    parse_dates=["invoice_date"], dtype={"invoice": str})
    s["month"] = s["invoice_date"].dt.to_period("M").dt.to_timestamp()
    sale = s[s["line_type"] == "Sale"]
    out = pd.DataFrame(index=pd.Index(months, name="month"))
    out["net_revenue"] = s.groupby("month")["revenue"].sum()
    out["gross_sales"] = sale.groupby("month")["revenue"].sum()
    returns = -s[s["line_type"] == "Return"].groupby("month")["revenue"].sum()
    out["orders"] = sale.groupby("month")["invoice"].nunique()
    out["avg_order_value"] = out["gross_sales"] / out["orders"]
    out["return_rate"] = returns.reindex(out.index).fillna(0) / out["gross_sales"]

    reg = sale.dropna(subset=["customer_id"])
    active = reg[["customer_id", "month"]].drop_duplicates()
    first = active.groupby("customer_id")["month"].min().rename("first_month")
    active = active.join(first, on="customer_id")
    out["active_customers"] = active.groupby("month").size()
    out["new_customers"] = active[active["month"] == active["first_month"]].groupby("month").size()
    out["returning_customers"] = out["active_customers"] - out["new_customers"]

    pairs = set(zip(active["customer_id"], active["month"]))
    m1 = {}
    for cust, fm in first.items():
        nxt = fm + pd.DateOffset(months=1)
        tot, back = m1.get(nxt, (0, 0))
        m1[nxt] = (tot + 1, back + ((cust, nxt) in pairs))
    out["m1_retention"] = pd.Series({k: b / t for k, (t, b) in m1.items()})

    days = reg[["customer_id", "invoice_date"]].drop_duplicates().sort_values(["customer_id", "invoice_date"])
    nxt = days.groupby("customer_id")["invoice_date"].shift(-1)
    quiet_day = days["invoice_date"] + pd.Timedelta(days=GAP_DAYS)
    lapsed = quiet_day[nxt.isna() | (nxt > quiet_day)]
    out["lapsed_customers"] = lapsed.dt.to_period("M").dt.to_timestamp().value_counts()
    out["lapsed_customers"] = out["lapsed_customers"].fillna(0)
    start = s["month"].min()  # first month: everyone looks new; no one can be 90 days quiet until month 4
    out.loc[out.index <= start, ["new_customers", "returning_customers"]] = float("nan")
    out.loc[out.index < start + pd.DateOffset(months=3), "lapsed_customers"] = float("nan")
    return out


def same(a, b):
    if pd.isna(a) and pd.isna(b):
        return True
    if pd.isna(a) or pd.isna(b):
        return False
    return abs(a - b) <= 1e-6 * max(1.0, abs(a), abs(b))


# ---- 2. facts for the latest month -------------------------------------------------
UNIT_FMT = {
    "usd": lambda v: f"${v / 1e6:.2f}M" if abs(v) >= 1e6 else (f"${v / 1e3:,.0f}K" if abs(v) >= 1e4 else f"${v:,.0f}"),
    "count": lambda v: f"{v:,.0f}",
    "ratio": lambda v: f"{v * 100:.1f}%",
    "change": lambda v: f"{v * 100:+.1f}%",
    "pp": lambda v: f"{v * 100:+.1f} pp",
}
BASE = [  # key, label, unit, how to compare with a year ago, which direction is good
    ("net_revenue", "Net revenue", "usd", "change", +1),
    ("orders", "Orders", "count", "change", +1),
    ("avg_order_value", "Average order value", "usd", "change", +1),
    ("active_customers", "Active customers", "count", "change", +1),
    ("new_customers", "New customers", "count", "change", +1),
    ("returning_customers", "Returning customers", "count", "change", +1),
    ("m1_retention", "Month-1 retention (last month's new customers who ordered again)", "ratio", "pp", +1),
    ("lapsed_customers", f"Customers gone quiet ({GAP_DAYS} days without an order)", "count", "change", -1),
    ("return_rate", "Return rate (returns as a share of sales)", "ratio", "pp", -1),
]


def month_name(ts):
    return ts.strftime("%B %Y")


def build_facts(ind):
    """ind: DataFrame indexed by month (Timestamp). Returns {key: {label, unit, value}} for the last month."""
    latest = ind.index.max()
    prev, year_ago = latest - pd.DateOffset(months=1), latest - pd.DateOffset(years=1)
    last3 = [latest - pd.DateOffset(months=i) for i in range(3)]
    last3_ya = [m - pd.DateOffset(years=1) for m in last3]
    f = {}

    def add(key, label, unit, value):
        f[key] = {"label": label, "unit": unit, "value": float(value)}

    for key, label, unit, cmp, _ in BASE:
        now, ya = ind.at[latest, key], ind.at[year_ago, key]
        add(key, f"{label}, {month_name(latest)}", unit, now)
        add(f"{key}_year_ago", f"{label}, {month_name(year_ago)}", unit, ya)
        if cmp == "change":
            add(f"{key}_yoy", f"{label}: change vs {month_name(year_ago)}", "change", now / ya - 1)
        else:
            add(f"{key}_yoy", f"{label}: change vs {month_name(year_ago)}, percentage points", "pp", now - ya)
    add("net_revenue_mom", f"Net revenue: change vs {month_name(prev)}", "change",
        ind.at[latest, "net_revenue"] / ind.at[prev, "net_revenue"] - 1)
    span = f"{month_name(last3[-1])} to {month_name(latest)}"
    span_ya = f"{month_name(last3_ya[-1])} to {month_name(year_ago)}"
    for key, label in [("new_customers", "New customers"), ("lapsed_customers", "Customers gone quiet"),
                       ("net_revenue", "Net revenue")]:
        unit = "usd" if key == "net_revenue" else "count"
        now, ya = ind.loc[last3, key].sum(), ind.loc[last3_ya, key].sum()
        add(f"{key}_3m", f"{label}, {span}", unit, now)
        add(f"{key}_3m_year_ago", f"{label}, {span_ya}", unit, ya)
        add(f"{key}_3m_yoy", f"{label}, {span}: change vs a year earlier", "change", now / ya - 1)
    for v in f.values():
        v["display"] = UNIT_FMT[v["unit"]](v["value"])
    return latest, year_ago, f


# ---- 3. checking a draft -----------------------------------------------------------
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
DATE_RE = re.compile(rf"\b(?:{MONTHS}|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+(?:19|20)\d\d\b")
NUM_RE = re.compile(r"(?<![\w.])([+\-−]?)(\$?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?"
                    r"(\s?(?:%|pp\b|percentage points?\b|[KM]\b))?")
UP = re.compile(r"\b(rose|risen|rise|up|grew|grown|growth|increased?|higher|gained?|climbed?|jumped?|improved?)\b", re.I)
DOWN = re.compile(r"\b(fell|fallen|fall|down|dropped|drop|declined?|lower|shrank|shrunk|slipped|slip|eased|worsened)\b", re.I)


def norm(t):
    return re.sub(r"\s+", "", t.replace("−", "-")).replace("percentagepoints", "pp").replace("percentagepoint", "pp")


def parse_number(m):
    sign, dollar, whole, dec, unit = m.groups()
    unit = norm(unit or "")
    value = float(whole.replace(",", "") + (dec or ""))
    places = len(dec) - 1 if dec else 0
    scale = {"K": 1e3, "M": 1e6}.get(unit, 1.0)
    if unit in ("%", "pp"):
        scale = 0.01
    kind = "pct" if unit == "%" else "pp" if unit == "pp" else "usd" if dollar else "count"
    return {"kind": kind, "value": value * scale, "half": 0.5 * 10 ** -places * scale,
            "sign": -1 if sign in "-−" and sign else (+1 if sign == "+" else 0)}


def numbers_in(text):
    """Number tokens in text, skipping dates like 'November 2011'. Also returns leftover digits."""
    stripped = DATE_RE.sub(" ", text)
    stripped = re.sub(r"(?<![\w$.,+\-])(?:19|20)\d\d(?![\d%]|[.,]\d|\s?(?:pp|[KM])\b)", " ", stripped)  # bare years
    tokens = [m for m in NUM_RE.finditer(stripped)]
    leftover = NUM_RE.sub(" ", stripped)
    return tokens, bool(re.search(r"\d", leftover))


KIND_FOR_UNIT = {"usd": "usd", "count": "count", "ratio": "pct", "change": "pct", "pp": "pp"}


def check_sentence(sent, facts):
    """Returns (rows for the check table, list of problems)."""
    text, claims = sent["text"], sent.get("claims", [])
    rows, problems = [], []
    tokens, leftover = numbers_in(text)
    if leftover:
        problems.append("has a number the checker can't read (write numbers like $2.25M, 1,660, 31.7%, +5.8 pp)")
    by_text = {}
    for c in claims:
        by_text.setdefault(norm(c["text"]), []).append(c)
    seen = set()
    for m in tokens:
        written = m.group(0).strip()
        n = norm(written)
        if n not in by_text:
            problems.append(f"'{written}' is not linked to a fact")
            rows.append({"number_written": written, "fact": "", "result": "No fact"})
            continue
        seen.add(n)
        claim = by_text[n][0]
        fact = facts.get(claim["fact"])
        if fact is None:
            problems.append(f"'{written}' cites unknown fact '{claim['fact']}'")
            rows.append({"number_written": written, "fact": claim["fact"], "result": "Unknown fact"})
            continue
        p, ok, why = parse_number(m), True, ""
        if p["kind"] != KIND_FOR_UNIT[fact["unit"]]:
            ok, why = False, f"written as {p['kind']} but {claim['fact']} is {fact['unit']} ({fact['display']})"
        elif abs(p["value"] - abs(fact["value"])) > p["half"] + 1e-9:
            ok, why = False, f"data says {fact['display']}"
        elif p["sign"] and fact["value"] and p["sign"] != (1 if fact["value"] > 0 else -1):
            ok, why = False, f"wrong sign; data says {fact['display']}"
        if ok and fact["unit"] in ("change", "pp"):
            shown_zero = fact["display"].lstrip("+-") in ("0.0%", "0.0 pp")
            want = "none" if shown_zero else ("up" if fact["value"] > 0 else "down")
            if claim.get("direction") != want and not shown_zero:
                ok, why = False, f"says {claim.get('direction')}, data says {want} ({fact['display']})"
            words_up, words_down = bool(UP.search(text)), bool(DOWN.search(text))
            if ok and want != "none" and words_up != words_down:
                said = "up" if words_up else "down"
                changes = [c for c in claims if facts.get(c["fact"], {}).get("unit") in ("change", "pp")]
                if all(c.get("direction") != said for c in changes):
                    ok, why = False, f"sentence reads '{said}' but the data says {want}"
        elif ok and claim.get("direction") not in (None, "none"):
            ok, why = False, f"{claim['fact']} is a level, not a change; direction should be none"
        if not ok:
            problems.append(f"'{written}' ({claim['fact']}): {why}")
        rows.append({"number_written": written, "fact": claim["fact"], "result": "Match" if ok else "Mismatch",
                     "why": why})
    for n in by_text:
        if n not in seen:
            problems.append(f"claimed '{by_text[n][0]['text']}' does not appear in the sentence")
    return rows, problems


def check_draft(draft, facts):
    results = []
    for i, sent in enumerate(draft["sentences"], 1):
        rows, problems = check_sentence(sent, facts)
        results.append({"position": i, "text": sent["text"], "rows": rows, "problems": problems})
    return results


# ---- drafting with Claude ----------------------------------------------------------
SCHEMA = {
    "type": "object",
    "properties": {
        "sentences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "claims": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "text": {"type": "string"},
                                "fact": {"type": "string"},
                                "direction": {"type": "string", "enum": ["up", "down", "none"]},
                            },
                            "required": ["text", "fact", "direction"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["text", "claims"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["sentences"],
    "additionalProperties": False,
}

SYSTEM = f"""You write the monthly commentary for a sales dashboard of a UK online gift wholesaler.
Amounts are US dollars converted from pounds at a fixed rate. The readers are the owners: plain business
language, no jargon, no hype.

Write 4 to 6 sentences about the latest full month. Lead with what the leading indicators (new customers,
returning customers, month-1 retention, customers gone quiet, order size, returns) say about the months ahead,
not just what revenue did. This business is very seasonal, so compare with the same month a year earlier;
use the month-on-month change only for revenue. The first sentence is the headline and must stand alone.
Keep each sentence under 35 words.

Numbers: use only numbers from the facts you are given, each written exactly as its "display" string
(you may drop a leading + or - and let the words carry the direction). No other numbers at all: no counts
of months, no rounded or derived figures, no ratios you computed. Month names with a year are fine.
For every number in a sentence, add a claim: the number exactly as written, the fact key, and its direction
(up or down for changes, none for levels). Every claim is checked by code against the data.

Be careful with causes: two years of data cannot prove that an indicator predicts revenue, so say what an
indicator suggests or is worth watching, not what it proves. Mention the caveats in the facts only where
they change the reading."""

CAVEATS = [
    "The data starts in December 2009, so customers counted as new in late 2009 and 2010 include some who had "
    "bought before; year-on-year falls in new customers are partly this effect.",
    "December 2011 is incomplete (the data ends on 9 December), so the latest full month is November 2011.",
]


def draft_with_claude(latest, facts, feedback_rounds):
    import anthropic

    client = anthropic.Anthropic()
    facts_json = json.dumps({k: {"label": v["label"], "display": v["display"]} for k, v in facts.items()}, indent=1)
    messages = [{"role": "user", "content":
                 f"Latest full month: {month_name(latest)}.\n\nFacts (key: label, display):\n{facts_json}\n\n"
                 f"Caveats:\n- " + "\n- ".join(CAVEATS)}]
    attempt = 0
    while True:
        attempt += 1
        resp = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # if a safety classifier declines, the API retries on a fallback model
            system=SYSTEM,
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=messages,
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("Claude declined to draft the commentary")
        if resp.stop_reason == "max_tokens":
            raise RuntimeError("Claude's draft was cut off (max_tokens)")
        text = next(b.text for b in resp.content if b.type == "text")
        draft = json.loads(text)
        results = check_draft(draft, facts)
        problems = [f"Sentence {r['position']}: {p}" for r in results for p in r["problems"]]
        feedback_rounds.append({"attempt": attempt, "problems": problems, "model": resp.model})
        if not problems or attempt >= MAX_ATTEMPTS:
            return draft, results, attempt, f"Claude API ({resp.model})"
        messages += [{"role": "assistant", "content": resp.content},
                     {"role": "user", "content": "The number checker found these problems:\n- " + "\n- ".join(problems)
                      + "\nRewrite the whole commentary with every number matching its fact."}]


# ---- main --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", action="store_true", help="print the facts and stop")
    ap.add_argument("--draft", type=Path, help="check this draft (JSON) instead of calling the API")
    args = ap.parse_args()

    sql = pd.read_csv(DATA / "monthly_indicators.csv", parse_dates=["month"]).set_index("month")
    sql = sql[METRICS]
    pdx = recompute_indicators(sql.index)[METRICS]
    cells = [(m, c, sql.at[m, c], pdx.at[m, c]) for m in sql.index for c in METRICS]
    bad_cells = [x for x in cells if not same(x[2], x[3])]
    print(f"indicator cells recomputed in pandas: {len(cells)}, mismatched: {len(bad_cells)}")
    for m, c, a, b in bad_cells[:10]:
        print(f"  {m:%Y-%m} {c}: SQL {a} vs pandas {b}")

    latest, year_ago, facts = build_facts(sql)
    _, _, facts_pd = build_facts(pdx)
    fact_mismatch = [k for k in facts if not same(facts[k]["value"], facts_pd[k]["value"])]
    print(f"facts for {month_name(latest)}: {len(facts)}, mismatched with recompute: {len(fact_mismatch)}")
    if args.facts:
        for k, v in facts.items():
            print(f"  {k:32} {v['display']:>10}  {v['label']}")
        return

    # Scoreboard for the report.
    board = []
    for i, (key, label, unit, cmp, good) in enumerate(BASE):
        ch = facts[f"{key}_yoy"]
        flat = abs(ch["value"]) < (0.01 if cmp == "change" else 0.005)
        signal = "Flat" if flat else ("Better" if ch["value"] * good > 0 else "Worse")
        board.append({"row_order": i + 1, "indicator": label.split(" (")[0], "latest": facts[key]["display"],
                      "year_ago": facts[f"{key}_year_ago"]["display"], "change": ch["display"], "signal": signal})
    pd.DataFrame(board).to_csv(DATA / "indicator_scoreboard.csv", index=False)

    feedback = []
    drafted_by, attempts, error = "", 0, ""
    if bad_cells or fact_mismatch:
        error = "SQL and the independent recompute disagree; commentary not drafted"
        draft, results = None, []
    elif args.draft:
        draft = json.loads(args.draft.read_text(encoding="utf-8"))
        results, attempts = check_draft(draft, facts), 1
        drafted_by = draft.get("drafted_by", "Draft file")
    else:
        try:
            draft, results, attempts, drafted_by = draft_with_claude(latest, facts, feedback)
        except Exception as e:  # no sign-in, network, refusal: keep going and say so in the report
            draft, results, error = None, [], f"{type(e).__name__}: {e}"

    for f in feedback:
        print(f"attempt {f['attempt']} ({f['model']}): {len(f['problems'])} problem(s)")
        for p in f["problems"]:
            print("   ", p)

    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    if draft is None:
        print("commentary not drafted:", error)
        prev = DATA / "commentary.csv"
        log_prev = DATA / "refresh_log.csv"
        keep = (prev.exists() and log_prev.exists()
                and pd.read_csv(log_prev).iloc[0].get("latest_month") == month_name(latest)
                and pd.read_csv(log_prev).iloc[0].get("numbers_failed") == 0)
        if not keep:
            pd.DataFrame([{"position": 1, "text": f"No commentary for {month_name(latest)} yet: {error}",
                           "numbers": 0, "status": "Not drafted"}]).to_csv(prev, index=False)
            pd.DataFrame(columns=["position", "sentence", "number_written", "fact", "fact_label", "value_in_data",
                                  "value_recomputed", "result"]).to_csv(DATA / "commentary_checks.csv", index=False)
        log = {"refreshed_at": now, "latest_month": month_name(latest), "drafted_by": "",
               "status": "Previous commentary kept" if keep else "Not drafted", "detail": error, "attempts": 0,
               "numbers_checked": 0, "numbers_failed": 0 if keep else -1, "sentences_dropped": 0,
               "indicator_cells_checked": len(cells), "indicator_cells_mismatched": len(bad_cells)}
        if keep:
            old = pd.read_csv(DATA / "refresh_log.csv").iloc[0].to_dict()
            log.update({k: old[k] for k in ("drafted_by", "attempts", "numbers_checked", "numbers_failed",
                                            "sentences_dropped")})
        pd.DataFrame([log]).to_csv(DATA / "refresh_log.csv", index=False)
        sys.exit(2 if keep else 1)  # 2: Claude unreachable, earlier checked commentary for this month kept

    commentary, checks, dropped = [], [], 0
    pos = 0
    for r in results:
        for row in r["rows"]:
            f = facts.get(row["fact"], {})
            checks.append({"position": r["position"], "sentence": r["text"], "number_written": row["number_written"],
                           "fact": row["fact"], "fact_label": f.get("label", ""),
                           "value_in_data": f.get("display", ""),
                           "value_recomputed": UNIT_FMT[f["unit"]](facts_pd[row["fact"]]["value"]) if f else "",
                           "result": row["result"]})
        if r["problems"]:
            dropped += 1
            continue
        pos += 1
        commentary.append({"position": pos, "text": r["text"], "numbers": len(r["rows"]), "status": "Checked"})
    n_checked = len(checks)
    n_failed = sum(c["result"] != "Match" for c in checks)
    pd.DataFrame(commentary).to_csv(DATA / "commentary.csv", index=False)
    pd.DataFrame(checks).to_csv(DATA / "commentary_checks.csv", index=False)
    pd.DataFrame([{"refreshed_at": now, "latest_month": month_name(latest), "drafted_by": drafted_by,
                   "status": "Drafted and checked", "detail": "", "attempts": attempts,
                   "numbers_checked": n_checked, "numbers_failed": n_failed, "sentences_dropped": dropped,
                   "indicator_cells_checked": len(cells), "indicator_cells_mismatched": len(bad_cells)}]
                 ).to_csv(DATA / "refresh_log.csv", index=False)
    print(f"\n{drafted_by}, {attempts} attempt(s): {len(commentary)} sentences kept, {dropped} dropped; "
          f"{n_checked} numbers checked, {n_failed} failed")
    for r in results:
        mark = "DROPPED" if r["problems"] else "ok"
        print(f"  [{mark}] {r['text']}")
        for p in r["problems"]:
            print(f"      - {p}")


if __name__ == "__main__":
    main()
