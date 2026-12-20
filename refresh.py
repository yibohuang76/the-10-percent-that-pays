"""One-command refresh for "The 10% That Pays": data -> indicators -> Claude commentary -> checks -> Power BI project.

    python -I refresh.py                 # refresh only if the source file changed since the last run
    python -I refresh.py --force         # refresh anyway (drafts new commentary with Claude)
    python -I refresh.py --source PATH   # use another copy of online_retail_II.xlsx

Steps:
  1. clean_retail.py   SQL cleaning, customers, cohorts, monthly leading indicators
  2. commentary.py     recompute every indicator in pandas, draft commentary with Claude, check every number
  3. build_powerbi.py  rebuild the Power BI project

When the data tables changed, the Power BI data cache (.pbi/cache.abf) is removed, so Power BI Desktop asks
for a refresh on open and never shows old charts beside new commentary. A code-only change keeps the cache.

Scheduled daily by schedule_refresh.ps1. Each run appends to refresh/history.log; refresh/last_run.log
holds the full output of the latest run.
"""
import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE_DIR = HERE / "refresh"
STATE = STATE_DIR / "state.json"
CACHE = HERE / "powerbi" / "The 10% That Pays.SemanticModel" / ".pbi" / "cache.abf"
DEFAULT_SOURCE = HERE / "raw" / "online_retail_II.xlsx"
# The pipeline code counts as input too: a change to the SQL or scripts also triggers a refresh.
CODE = ["clean_retail.py", "commentary.py", "build_powerbi.py", "sql/*.sql"]
# What decides the numbers in the data tables. (The CSVs themselves can't be compared: Hyper sums in
# parallel, so the last digits of a total can differ between runs of the same data.)
DATA_CODE = ["clean_retail.py", "sql/*.sql"]


def fingerprint(source, patterns=CODE):
    h = hashlib.sha256()
    for p in [source] + sorted(f for pat in patterns for f in HERE.glob(pat)):
        h.update(p.name.encode())
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest()


def run(step, args, out):
    out.write(f"\n=== {step} ===\n")
    out.flush()
    r = subprocess.run([sys.executable, "-I", *args], cwd=HERE, stdout=out, stderr=subprocess.STDOUT)
    return r.returncode


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    args = ap.parse_args()
    STATE_DIR.mkdir(exist_ok=True)
    started = dt.datetime.now()

    def history(msg):
        line = f"{started:%Y-%m-%d %H:%M}  {msg}"
        print(line)
        with open(STATE_DIR / "history.log", "a", encoding="utf-8") as h:
            h.write(line + "\n")

    if not args.source.exists():
        history(f"FAILED: source file not found: {args.source}")
        return 2
    fp = fingerprint(args.source)
    old = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if fp == old.get("fingerprint") and not args.force:
        history("No change in the data or pipeline; nothing to do")
        return 0

    with open(STATE_DIR / "last_run.log", "w", encoding="utf-8") as out:
        out.write(f"Refresh started {started:%Y-%m-%d %H:%M:%S}, source {args.source}\n")
        if run("clean_retail.py", ["clean_retail.py", str(args.source)], out):
            history("FAILED at clean_retail.py (see refresh/last_run.log)")
            return 1
        commentary_rc = run("commentary.py", ["commentary.py"], out)
        if run("build_powerbi.py", ["build_powerbi.py"], out):
            history("FAILED at build_powerbi.py (see refresh/last_run.log)")
            return 1

    data_fp = fingerprint(args.source, DATA_CODE)
    if data_fp != old.get("data_fingerprint") and CACHE.exists():
        CACHE.unlink()  # Power BI will ask for a refresh instead of showing old numbers
    STATE.write_text(json.dumps({"fingerprint": fp, "data_fingerprint": data_fp,
                                 "refreshed_at": started.isoformat(timespec="seconds")}),
                     encoding="utf-8")
    note = {0: "commentary drafted by Claude and checked",
            2: "Claude not reachable, kept the checked commentary already written for this month"}.get(
        commentary_rc, "commentary NOT drafted (see refresh/last_run.log; usually a missing Claude sign-in)")
    history(f"Refreshed: data, indicators and Power BI project rebuilt; {note}")
    return 0 if commentary_rc in (0, 2) else 3


if __name__ == "__main__":
    sys.exit(main())
