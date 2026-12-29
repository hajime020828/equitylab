r"""Check unverified fields against real Bloomberg responses (run at the office with the terminal ON). Nothing is written to the DB.

    python bloomberg\probe_bbg_fields.py            # -> screen + out\probe_fields.md (paste into the in-house AI)

What is checked (docs\DB_REQUIREMENTS.md R25, R27):
  Fundamentals  BS_TOT_ASSET / CF_CASH_FROM_OPER / IS_OPER_INC / TOT_COMMON_EQY   (quarterly BDH)
  Estimates     BEST_DPS / BEST_OPP                                                (weekly BDH, 1BF)
The same request also fetches "Proven" items, so units and definitions are cross-checked within Bloomberg alone:
  IS_OPER_INC / SALES_REV_TURN ≈ OPER_MARGIN (%)            -> definition and unit of operating income
  TOT_COMMON_EQY / (BOOK_VAL_PER_SH × EQY_SH_OUT) ≈ 1       -> unit of equity (off by 1e6 if EQY_SH_OUT is in millions of shares)
  BS_TOT_ASSET / TOT_COMMON_EQY                             -> leverage (banks above 10x, manufacturers 2-3x)
  CF_CASH_FROM_OPER / NET_INCOME                            -> a hint as to single-quarter vs cumulative
  BEST_DPS / PX_LAST ≈ EQY_DVD_YLD_IND (%)                  -> unit of estimated DPS
  BEST_OPP / (sum of IS_OPER_INC over the last 4 quarters)  -> unit of estimated operating profit
The verdict is a rule of thumb: "does the ratio fall in the expected range". The final call is the comparison with the
earnings releases (kessan tanshin) (DB_REQUIREMENTS.md §6).
Only 6 names × a few items are fetched, so the effect on the monthly limit is very small.
It has not been possible to test this at home without a terminal (on a connection failure it prints NO_TERMINAL and exits).
"""
from __future__ import annotations

import datetime as dt
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECS = ["7203 JT Equity", "8306 JT Equity", "9984 JT Equity", "6861 JT Equity", "8058 JT Equity", "1301 JT Equity"]
FUND_NEW = ["BS_TOT_ASSET", "CF_CASH_FROM_OPER", "IS_OPER_INC", "TOT_COMMON_EQY"]
FUND_REF = ["SALES_REV_TURN", "NET_INCOME", "OPER_MARGIN", "BOOK_VAL_PER_SH"]
EST_NEW = ["BEST_DPS", "BEST_OPP"]
EST_REF = ["BEST_EPS", "BEST_SALES"]
SNAP = ["PX_LAST", "EQY_SH_OUT", "EQY_DVD_YLD_IND", "CUR_MKT_CAP"]


def fnum(v):
    try:
        x = float(v)
        return x if x == x else None
    except (TypeError, ValueError):
        return None


def ratio(a, b):
    a, b = fnum(a), fnum(b)
    return a / b if a is not None and b not in (None, 0) else None


def fmt(v, d=3):
    return "–" if v is None else (f"{v:,.{d}f}" if abs(v) < 1e6 else f"{v:.4g}")


def verdict(x, lo, hi):
    return "–" if x is None else ("OK" if lo <= x <= hi else "CHECK")


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    from bloombergdb import bbg_fetch as bf
    from bloombergdb import config
    try:
        ses = bf.start_session(config.bbg_host(), config.bbg_port())
    except Exception as e:  # noqa: BLE001
        print(f"NO_TERMINAL: cannot connect to Bloomberg ({e}). Run this on an office PC that is logged in to the terminal.")
        return 1
    today = dt.date.today()
    lines = [f"# Bloomberg unverified field check  {dt.datetime.now():%Y-%m-%d %H:%M}", ""]
    try:
        snap = bf.reference_data(ses, SECS, SNAP)
        fund = bf.historical_data(ses, SECS, FUND_NEW + FUND_REF, (today - dt.timedelta(days=800)).isoformat(),
                                  today.isoformat(), unadjusted=False, periodicity="QUARTERLY")
        est = bf.historical_data(ses, SECS, EST_NEW + EST_REF, (today - dt.timedelta(days=45)).isoformat(),
                                 today.isoformat(), unadjusted=False, periodicity="WEEKLY",
                                 overrides={"BEST_FPERIOD_OVERRIDE": "1BF"})
    finally:
        ses.stop()

    lines += ["## 1. Was anything returned (latest values)", "", "| Name | " + " | ".join(FUND_NEW + EST_NEW) + " |",
              "|---|" + "---|" * len(FUND_NEW + EST_NEW)]
    got = {f: 0 for f in FUND_NEW + EST_NEW}
    last_f, last_e = {}, {}
    for s in SECS:
        fq = sorted((fund.get(s) or {}).items())
        eq = sorted((est.get(s) or {}).items())
        last_f[s] = fq
        last_e[s] = eq[-1][1] if eq else {}
        lf = fq[-1][1] if fq else {}
        row = []
        for f in FUND_NEW:
            v = fnum(lf.get(f)); got[f] += v is not None; row.append(fmt(v, 1))
        for f in EST_NEW:
            v = fnum(last_e[s].get(f)); got[f] += v is not None; row.append(fmt(v, 2))
        lines.append(f"| {s.split()[0]} (period end {fq[-1][0] if fq else '–'}) | " + " | ".join(row) + " |")
    lines += ["", "Coverage: " + ", ".join(f"{f} {n}/{len(SECS)}" for f, n in got.items()), "",
              "## 2. Cross-check of units and definitions (within Bloomberg)", "",
              "| Name | Operating income/sales vs OPER_MARGIN | Equity/(BPS × shares) | Total assets/equity | Operating CF/net income | BEST_DPS/price vs div yield | BEST_OPP/operating income, 4-quarter sum |",
              "|---|---|---|---|---|---|---|"]
    for s in SECS:
        fq = last_f[s]
        lf = fq[-1][1] if fq else {}
        sn = snap.get(s) or {}
        m = ratio(lf.get("IS_OPER_INC"), lf.get("SALES_REV_TURN"))
        om = fnum(lf.get("OPER_MARGIN"))
        c1 = "–" if m is None or om is None else f"{m * 100:.1f}% vs {om:.1f}% [{verdict(abs(m * 100 - om), 0, 1.0)}]"
        bps, sh = fnum(lf.get("BOOK_VAL_PER_SH")), fnum(sn.get("EQY_SH_OUT"))
        r2 = ratio(lf.get("TOT_COMMON_EQY"), bps * sh if bps and sh else None)
        c2 = "–" if r2 is None else f"{r2:.4g} [{'OK (same unit)' if 0.7 <= r2 <= 1.4 else 'OK (shares in millions)' if 0.7e-6 <= r2 <= 1.4e-6 or 0.7e6 <= r2 <= 1.4e6 else 'CHECK'}]"
        r3 = ratio(lf.get("BS_TOT_ASSET"), lf.get("TOT_COMMON_EQY"))
        c3 = "–" if r3 is None else f"{r3:.1f}x [{verdict(r3, 1.0, 40)}]"
        r4 = ratio(lf.get("CF_CASH_FROM_OPER"), lf.get("NET_INCOME"))
        c4 = "–" if r4 is None else f"{r4:.2f} [{verdict(abs(r4), 0.05, 20)}]"
        dy, dps = fnum(sn.get("EQY_DVD_YLD_IND")), ratio(last_e[s].get("BEST_DPS"), sn.get("PX_LAST"))
        c5 = "–" if dps is None or dy is None else f"{dps * 100:.2f}% vs {dy:.2f}% [{verdict(abs(dps * 100 - dy), 0, 1.5)}]"
        op4 = [fnum(v.get("IS_OPER_INC")) for _, v in fq[-4:]]
        r6 = ratio(last_e[s].get("BEST_OPP"), sum(x for x in op4 if x is not None) if len([x for x in op4 if x is not None]) == 4 else None)
        c6 = "–" if r6 is None else f"{r6:.2f} [{verdict(r6, 0.3, 3.0)}]"
        lines.append(f"| {s.split()[0]} | {c1} | {c2} | {c3} | {c4} | {c5} | {c6} |")
    lines += ["", "## 3. How to read this", "",
              "- \"–\" = no value was returned (wrong field name / no entitlement / not available for that name). Do not adopt an item that is \"–\" for every name.",
              "- \"CHECK\" = outside the expected range. Either a unit mismatch (yen vs millions of yen) or a definition mismatch. Compare with the earnings release (kessan tanshin).",
              "- For the bank (8306) operating income, operating CF and sales are defined differently from ordinary operating companies, so a \"CHECK\" on 8306 alone is expected.",
              "- If operating CF/net income swings widely from quarter to quarter, the values may be cumulative (confirm before summing the last 4 quarters).",
              "- Even if an item is OK here, add it to ingest only after it has passed the 3 checks in DB_REQUIREMENTS.md §6 (match with the earnings release, continuity across splits, plausibility of the top/bottom names)."]
    text = "\n".join(lines)
    print(text)
    os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
    path = os.path.join(HERE, "out", "probe_fields.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print(f"\n→ {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
