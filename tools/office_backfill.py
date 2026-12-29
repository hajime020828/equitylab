r"""Step runner that fills the gaps in BloombergDB at the office (Bloomberg terminal ON). It only calls the existing bloombergdb commands in order.

    python tools\office_backfill.py                 # only shows what would be run (DRY-RUN)
    python tools\office_backfill.py --run 1         # run stage 1 only
    python tools\office_backfill.py --run 2,3       # stages 2 and 3
    python tools\office_backfill.py --run all --from 2014-01-01

- Each stage has the same number as in docs\DB_REQUIREMENTS.md §8. After running, check the result with tools\db_audit.py.
- If a run hits the Bloomberg monthly limit [LIMIT] (exit code 3), it stops right there. Once the limit has reset, run the
  same command again and it resumes where it left off (bloombergdb itself is gap-free).
- The BloombergDB code is not changed. Unverified fields (R25, R27) are not added to ingest, so this procedure does not fill them
  (check with bloomberg\probe_bbg_fields.py -> adding them to FUND_FIELD_MAP / ESTIMATE_FIELD_MAP in ingest.py is done at the office).
- NOTE: there is no terminal at home, so the stages that call Bloomberg have not been run and verified. Only the DRY-RUN
  listing and stage 1 (which needs no terminal) have been confirmed.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable


def bbg_root() -> str:
    import bloombergdb
    return os.path.dirname(os.path.dirname(os.path.abspath(bloombergdb.__file__)))


def stages(d_from: str, topix_db: str | None) -> list[dict]:
    ing = [PY, "-m", "bloombergdb", "ingest"]
    root = bbg_root()
    db = ["--db", topix_db] if topix_db else []
    return [
        dict(n=1, bbg=False, title="Attribute CSV and Japanese names (no Bloomberg needed -> prepares R07, R10)", req="R07 R08 R10",
             cmds=[[PY, os.path.join(HERE, "tools", "export_jpx_master.py"), "--apply"] + db],
             note="For a DB that does not reconcile with the published weights, index_shares is not exported (the safe side). "
                  "Also put the latest topixweight_YYYYMMDD.csv in data\\ref. "
                  "Japanese names: with the terminal ON, run `python scripts\\fix_names_en.py --apply` "
                  "(on the BloombergDB side; the first run consumes the limit with about 3,700 NAME_KANJI requests)."),
        dict(n=2, bbg=True, title="Extend quotes, shares and market cap (latest values) to all listed names", req="R06",
             cmds=[ing + ["--universe", "--points", "--skip-prices"]],
             note="The targets are the existing listed names, so the number of unique securities does not increase."),
        dict(n=3, bbg=True, title=f"Backfill prices and traded value to {d_from} (full rebuild) + macro series", req="R20 R28",
             cmds=[ing + ["--rebuild-prices", "--from", d_from], ing + ["--series", "--from", d_from]],
             note="--rebuild-prices re-fetches and replaces prices_daily (written to staging and swapped in on completion; "
                  "existing data is untouched if it stops midway). "
                  "The number of data points is large and it is expected to take several nights. "
                  "If you normally run `scripts\\nightly_rebuild_all.py`, "
                  f"changing its D_FROM to {d_from} and running that instead carries straight on through the subsequent "
                  "split rebuild and the all-names reconciliation."),
        dict(n=4, bbg=True, title=f"Extend shares, market cap (monthly), fundamentals and estimates back to {d_from}, for all listed names", req="R22 R23 R24 R26",
             cmds=[ing + ["--universe", "--skip-prices", "--facts", "--facts-from", d_from],
                   ing + ["--universe", "--skip-prices", "--fundamentals", "--fundamentals-from", d_from],
                   ing + ["--topix", "--skip-prices", "--estimates", "--estimates-from", d_from]],
             note="Estimates are fetched only for TOPIX constituents, where there is coverage (--topix)."),
        dict(n=5, bbg=True, title="Check the unverified fields (nothing is written to the DB)", req="R25 R27",
             cmds=[[PY, os.path.join(HERE, "bloomberg", "probe_bbg_fields.py")]],
             note="Read the result in out\\probe_fields.md and add only the items that passed to ingest.py (office work)."),
        dict(n=6, bbg=False, title="Register delisted names in securities (no Bloomberg needed)", req="R21",
             cmds=[[PY, os.path.join(root, "scripts", "add_delisted_from_topixdb.py"), "--apply"] + db],
             note="Only rows with active=0 are registered. --universe only covers active=1, so prices, shares and fundamentals "
                  "for delisted names have to be fetched separately with "
                  "`ingest --tickers <code,...> --from <start>` (do this last because it increases the number of unique securities; not implemented). "
                  "Loading the TOPIX constituent history (R29) into index_membership is not implemented either."),
        dict(n=7, bbg=False, title="Audit", req="all",
             cmds=[[PY, os.path.join(HERE, "tools", "db_audit.py"), "--fail-only"]], note=""),
    ]


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Fill the gaps in BloombergDB with existing commands (for office use)")
    ap.add_argument("--run", default=None, help="stage(s) to run (e.g. 1 / 2,3 / all). Without it, the plan is only displayed")
    ap.add_argument("--from", dest="d_from", default="2014-01-01", help="backfill start date (default 2014-01-01)")
    ap.add_argument("--topix-db", default=None, help="path to ffw's topix_index.db (default: each script's own default)")
    a = ap.parse_args()
    st = stages(a.d_from, a.topix_db)
    want = None if not a.run else ({s["n"] for s in st} if a.run == "all" else {int(x) for x in a.run.split(",")})
    root = bbg_root()
    print(f"BloombergDB: {root}\n")
    for s in st:
        on = want is not None and s["n"] in want
        print(f"[Stage {s['n']}] {s['title']}   → {s['req']}{'   (Bloomberg terminal required)' if s['bbg'] else ''}")
        for c in s["cmds"]:
            print("    " + " ".join(f'"{x}"' if " " in x else x for x in c).replace(PY, "python"))
        if s["note"]:
            print(f"    Note: {s['note']}")
        if not on:
            print()
            continue
        for c in s["cmds"]:
            print(f"\n>>> Running: {' '.join(c[1:])}", flush=True)
            rc = subprocess.call(c, cwd=root)
            if rc == 3:
                print("\n[LIMIT] Stopped at the Bloomberg monthly limit. Once the limit has reset, run the same command again and it resumes where it left off.")
                return 3
            if rc not in (0, 1) or (rc == 1 and s["n"] != 7):
                print(f"\n[STOPPED] Exit code {rc}. Check the output above (the later stages were not run).")
                return rc
        print()
    if want is None:
        print("(Display only. To run, specify a stage, e.g. --run 1)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
