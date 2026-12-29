"""Machine-check whether BloombergDB meets the requirements in docs\\DB_REQUIREMENTS.md.

    python tools\\db_audit.py              # table on screen + out\\db_audit.md (paste as-is into the in-house AI) + out\\db_audit.json
    python tools\\db_audit.py --fail-only  # failures only

No Bloomberg terminal is needed (it only reads stored data). Reads go through the public bloombergdb functions only.
Exit code: 0 = every mandatory (P0) requirement is PASS / 1 = at least one P0 FAIL.
Requirement IDs (R01...) map one-to-one to §3 of DB_REQUIREMENTS.md. If a requirement changes, update both.
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "out")
TARGET_START = "2015-01-31"      # target history start (data must exist from on or before this date)
MIN_START_DAYS = 252             # minimum number of business days BasketLab needs to run
CHECKS = []


def check(rid, prio, title, need):
    def deco(fn):
        CHECKS.append((rid, prio, title, need, fn))
        return fn
    return deco


class Ctx:
    """Loaded data shared across checks (each heavy read happens only once)."""

    def __init__(self):
        import bloombergdb as b
        from bloombergdb import config
        self.b, self.root = b, config.data_root()
        self.uni_all = b.get_universe(active=False)
        self.uni = self.uni_all[self.uni_all["active"] == 1]
        self.tk = list(self.uni["ticker"])
        self.n = len(self.tk)
        self.close = b.scan_panel(self.tk, "close", adjust=True)
        self.turn = b.scan_panel(self.tk, "turnover")
        self.dates = [str(d)[:10] for d in self.close.index]
        self.topix = set(b.get_index_members("TPX Index"))
        self.today = dt.date.today()

    def point_cov(self, field):
        d = self.b.get_point(self.tk, field)
        return sum(1 for t in self.tk if d.get(t) not in (None, ""))


def pct(a, b):
    return f"{a:,}/{b:,} ({a / b * 100:.1f}%)" if b else "0/0"


def bdays_stale(last: str, today: dt.date) -> int:
    return int(np.busday_count(last, today.isoformat()))


# ───────────────────────── P0: mandatory for BasketLab to work correctly ─────────────────────────
@check("R01", "P0", "Daily prices: latest-date coverage across all listed names", "Latest-date close for at least 98% of active names")
def r01(c):
    have = int(c.close.iloc[-1].notna().sum())
    return ("PASS" if have / c.n >= 0.98 else "FAIL"), f"{pct(have, c.n)} @ {c.dates[-1]}"


@check("R02", "P0", "Daily prices: freshness", "Latest date within the last 2 business days")
def r02(c):
    s = bdays_stale(c.dates[-1], c.today)
    return ("PASS" if s <= 2 else "FAIL"), f"latest {c.dates[-1]} ({s} business days before today)"


@check("R03", "P0", "Daily prices: minimum history", f"At least {MIN_START_DAYS} business days")
def r03(c):
    return ("PASS" if len(c.dates) >= MIN_START_DAYS else "FAIL"), f"{len(c.dates)} business days (from {c.dates[0]})"


@check("R04", "P0", "Traded value (turnover): coverage", "Positive 20-day average for at least 98% of active names")
def r04(c):
    adv = c.turn.iloc[-20:].mean()
    have = int((adv > 0).sum())
    return ("PASS" if have / c.n >= 0.98 else "FAIL"), pct(have, c.n)


@check("R05", "P0", "Market cap CUR_MKT_CAP (latest value): all names", "At least 98% of active names")
def r05(c):
    have = c.point_cov("CUR_MKT_CAP")
    return ("PASS" if have / c.n >= 0.98 else "FAIL"), pct(have, c.n)


@check("R06", "P0", "Quotes PX_BID / PX_ASK (latest value): all names", "At least 95% of active names (names without quotes get the median as their cost proxy)")
def r06(c):
    bid, ask = c.b.get_point(c.tk, "PX_BID"), c.b.get_point(c.tk, "PX_ASK")
    have = sum(1 for t in c.tk if bid.get(t) and ask.get(t))
    return ("PASS" if have / c.n >= 0.95 else "FAIL"), pct(have, c.n)


@check("R07", "P0", "TSE-33 sector and size segment: all listed names", "The JPX list of TSE-listed issues (ref\\jpx_master_*.csv) exists and covers at least 98% of active names")
def r07(c):
    files = sorted(glob.glob(os.path.join(c.root, "ref", "jpx_master_*.csv")))
    if not files:
        tw = sorted(glob.glob(os.path.join(c.root, "ref", "topixweight_*.csv")))
        return "FAIL", f"no jpx_master_*.csv (currently only the {len(c.topix):,} TOPIX names in the topixweight CSV have a TSE-33 sector; {len(tw)} file(s))"
    df = pd.read_csv(files[-1], dtype=str, encoding="utf-8-sig")
    df.columns = [str(x).strip().lower() for x in df.columns]
    if "code" not in df.columns or "sector33" not in df.columns:
        return "FAIL", f"{os.path.basename(files[-1])}: columns code / sector33 are missing (columns: {list(df.columns)[:8]})"
    codes = set(df.loc[df["sector33"].notna(), "code"].str.strip())
    have = sum(1 for s in c.uni["sec_code"] if str(s) in codes)
    ish = int(pd.to_numeric(df.get("index_shares"), errors="coerce").gt(0).sum()) if "index_shares" in df.columns else 0
    return ("PASS" if have / c.n >= 0.98 else "FAIL"), f"{os.path.basename(files[-1])}: {pct(have, c.n)} · index_shares for {ish:,} names"


@check("R08", "P0", "TOPIX constituent weight CSV: freshness", "As-of date of ref\\topixweight_YYYYMMDD.csv within 45 days")
def r08(c):
    files = sorted(glob.glob(os.path.join(c.root, "ref", "topixweight_*.csv")))
    if not files:
        return "FAIL", "no file (BasketLab falls back to cap-weighting = rough weights with no free-float adjustment)"
    ymd = os.path.basename(files[-1]).split("_")[-1][:8]
    age = (c.today - dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))).days
    return ("PASS" if age <= 45 else "FAIL"), f"{os.path.basename(files[-1])} ({age} days since the as-of date) · {len(files)} file(s) stored"


@check("R09", "P0", "Benchmark series TPX / NKY / TPXDDVD", "All 3 series run up to the latest price date")
def r09(c):
    s = c.b.get_series(["TPX Index", "NKY Index", "TPXDDVD Index"], start=c.dates[-10])
    last = s.groupby("series_id")["obs_date"].max().astype(str).str[:10].to_dict()
    ok = all(last.get(k, "") >= c.dates[-1] for k in ("TPX Index", "NKY Index", "TPXDDVD Index"))
    return ("PASS" if ok else "FAIL"), ", ".join(f"{k.split()[0]} {v}" for k, v in sorted(last.items())) or "none"


@check("R10", "P0", "Company name (Japanese) name_jp", "At least 95% of active names")
def r10(c):
    have = int(c.uni["name_jp"].notna().sum()) if "name_jp" in c.uni else 0
    return ("PASS" if have / c.n >= 0.95 else "FAIL"), pct(have, c.n)


@check("R11", "P0", "Split-adjustment sanity", "At most 5 cases of |daily return| ≥ 60% among TOPIX constituents in the last 250 days")
def r11(c):
    cols = [t for t in c.close.columns if t in c.topix]
    r = c.close[cols].iloc[-251:].pct_change(fill_method=None).abs()
    hits = r.stack()
    hits = hits[hits >= 0.6]
    ex = ", ".join(f"{t.split()[0]}@{str(d)[:10]}" for (d, t) in list(hits.index)[:5])
    return ("PASS" if len(hits) <= 5 else "FAIL"), f"{len(hits)} case(s)" + (f" (e.g. {ex})" if len(hits) else "")


# ───────────────────────── P1: needed by the factor model (jpfactor) ─────────────────────────
@check("R20", "P1", "Daily prices: long history", f"From on or before {TARGET_START} (2,000+ business days; for estimating factor returns and covariance)")
def r20(c):
    ok = c.dates[0] <= TARGET_START
    return ("PASS" if ok else "FAIL"), f"from {c.dates[0]}, {len(c.dates)} business days"


@check("R21", "P1", "Delisted names included (survivorship bias)", "securities contains names with active=0 and their prices are stored")
def r21(c):
    dead = c.uni_all[c.uni_all["active"] != 1]
    if dead.empty:
        return "FAIL", "0 names with active=0"
    p = c.b.scan_panel(list(dead["ticker"])[:400], "close")
    n = 0 if p is None or p.empty else int(p.notna().any().sum())
    return ("PASS" if n > 0 else "FAIL"), f"{n:,} of {len(dead):,} delisted names have prices"


def _facts(c, field):
    f = c.b.get_facts(c.tk, [field])
    if f.empty:
        return 0, "", ""
    return f["ticker"].nunique(), str(f["obs_date"].min())[:10], str(f["obs_date"].max())[:10]


@check("R22", "P1", "Shares outstanding EQY_SH_OUT history (monthly): all names", f"At least 95% of active names · from on or before {TARGET_START} · latest within 45 days")
def r22(c):
    n, lo, hi = _facts(c, "EQY_SH_OUT")
    fresh = hi and (c.today - dt.date.fromisoformat(hi)).days <= 45
    ok = n / c.n >= 0.95 and lo and lo <= TARGET_START and fresh
    return ("PASS" if ok else "FAIL"), f"{pct(n, c.n)} · {lo} to {hi}"


@check("R23", "P1", "Market cap CUR_MKT_CAP history (monthly): all names", f"At least 95% of active names · from on or before {TARGET_START} · latest within 45 days")
def r23(c):
    n, lo, hi = _facts(c, "CUR_MKT_CAP")
    fresh = hi and (c.today - dt.date.fromisoformat(hi)).days <= 45
    ok = n / c.n >= 0.95 and lo and lo <= TARGET_START and fresh
    return ("PASS" if ok else "FAIL"), f"{pct(n, c.n)} · {lo} to {hi}"


@check("R24", "P1", "Quarterly fundamentals (with announcement date): all names", f"At least 90% of active names · from on or before {TARGET_START} · announce_date missing in under 5%")
def r24(c):
    f = c.b.get_fundamentals()
    if f.empty:
        return "FAIL", "no data"
    f = f[f["ticker"].isin(set(c.tk))]
    n, lo, hi = f["ticker"].nunique(), str(f["period_end"].min())[:10], str(f["period_end"].max())[:10]
    na = float(f["announce_date"].isna().mean())
    ok = n / c.n >= 0.90 and lo <= TARGET_START and na < 0.05
    return ("PASS" if ok else "FAIL"), f"{pct(n, c.n)} · period ends {lo} to {hi} · announcement date missing {na * 100:.1f}%"


@check("R25", "P1", "Additional fundamentals items (for LEV / QUALITY / G_OP)", "4 columns tot_assets, cfo, oper_inc, tot_equity in fundamentals")
def r25(c):
    f = c.b.get_fundamentals(tickers=["7203 JT Equity"])
    want = ["tot_assets", "cfo", "oper_inc", "tot_equity"]
    have = [w for w in want if w in f.columns and f[w].notna().any()]
    return ("PASS" if len(have) == 4 else "FAIL"), f"columns present: {have or 'none'} (current columns: {[x for x in f.columns if x not in ('ingest_ts', 'run_id')]})"


@check("R26", "P1", "Analyst estimates 1BF (EPS, sales): TOPIX", "BEST_EPS for at least 65% of TOPIX constituents · latest within 10 days · at least 2 years of history")
def r26(c):
    e = c.b.get_estimates(fperiod="1BF", fields=["best_eps"])
    if e.empty:
        return "FAIL", "no data"
    e = e[e["best_eps"].notna()]
    lo, hi = str(e["date"].min())[:10], str(e["date"].max())[:10]
    n = e[e["ticker"].isin(c.topix)]["ticker"].nunique()
    stale = (dt.date.fromisoformat(c.dates[-1]) - dt.date.fromisoformat(hi)).days
    yrs = (dt.date.fromisoformat(hi) - dt.date.fromisoformat(lo)).days / 365
    ok = n / max(1, len(c.topix)) >= 0.65 and stale <= 10 and yrs >= 2
    return ("PASS" if ok else "FAIL"), f"TOPIX {pct(n, len(c.topix))} · {lo} to {hi}"


@check("R27", "P1", "Additional estimate items (for DY / G_OP)", "2 columns best_dps, best_opp in estimates")
def r27(c):
    e = c.b.get_estimates(tickers=["7203 JT Equity"], fperiod="1BF")
    have = [w for w in ("best_dps", "best_opp") if w in e.columns and e[w].notna().any()]
    return ("PASS" if len(have) == 2 else "FAIL"), f"columns present: {have or 'none'}"


@check("R28", "P1", "Macro series USDJPY / GTJPY10Y", f"From on or before {TARGET_START} up to within 5 business days of the latest price date")
def r28(c):
    s = c.b.get_series(["USDJPY Curncy", "GTJPY10Y Govt"])
    g = s.groupby("series_id")["obs_date"].agg(["min", "max"]).astype(str)
    ok = len(g) == 2 and all(str(r["min"])[:10] <= TARGET_START and bdays_stale(str(r["max"])[:10], dt.date.fromisoformat(c.dates[-1])) <= 5
                             for _, r in g.iterrows())
    return ("PASS" if ok else "FAIL"), "; ".join(f"{k.split()[0]} {str(r['min'])[:10]} to {str(r['max'])[:10]}" for k, r in g.iterrows()) or "none"


@check("R29", "P1", "TOPIX constituent history (PIT)", "Past membership can be reconstructed (the membership of 1 year ago is retrievable separately from the current one)")
def r29(c):
    ago = (dt.date.fromisoformat(c.dates[-1]) - dt.timedelta(days=365)).isoformat()
    past = set(c.b.get_index_members("TPX Index", asof=ago))
    if not past:
        return "FAIL", f"0 constituents as of {ago} (membership can only be reconstructed from the date recording started)"
    diff = len(past ^ c.topix)
    return ("PASS" if diff > 0 else "FAIL"), f"{ago}: {len(past):,} names · differs from the current membership by {diff}"


@check("R30", "P1", "Nikkei 225 constituents and weights", "nikkei_weight exists and is within 100 days (for BasketLab's Nikkei benchmark comparison and N225 factors)")
def r30(c):
    files = sorted(glob.glob(os.path.join(c.root, "parquet", "nikkei_weight", "*.parquet")))
    if not files:
        return "FAIL", "none"
    ymd = os.path.basename(files[-1]).replace(".parquet", "").split("_")[-1]
    age = (c.today - dt.date.fromisoformat(ymd)).days
    return ("PASS" if age <= 100 else "FAIL"), f"{os.path.basename(files[-1])} ({age} days since the as-of date)"


@check("R31", "P1", "Dividend history DVD_HIST (proxy for DY; total return)", "dividend rows in events for at least 80% of TOPIX constituents")
def r31(c):
    e = c.b.get_events(event_type="dividend")
    n = e[e["ticker"].isin(c.topix)]["ticker"].nunique() if not e.empty else 0
    return ("PASS" if n / max(1, len(c.topix)) >= 0.8 else "FAIL"), f"TOPIX {pct(n, len(c.topix))}"


# ───────────────────────── P2: nice to have (execution, supply/demand) ─────────────────────────
@check("R40", "P2", "Closing and opening auction volume (open_volume / close_volume)", "Last 60 days · at least 90% of active names (for estimating the close and open share of volume)")
def r40(c):
    p = c.b.scan_panel(c.tk, "close_volume", start=c.dates[-60])
    have = int(p.notna().any().sum()) if p is not None and not p.empty else 0
    return ("PASS" if have / c.n >= 0.9 else "FAIL"), pct(have, c.n)


@check("R41", "P2", "Margin balances and foreign ownership ratio (public data)", "ref\\margin_*.csv and ref\\foreign_own_*.csv exist")
def r41(c):
    m = glob.glob(os.path.join(c.root, "ref", "margin_*.csv"))
    f = glob.glob(os.path.join(c.root, "ref", "foreign_own_*.csv"))
    return ("PASS" if m and f else "FAIL"), f"margin {len(m)} file(s) · foreign_own {len(f)} file(s)"


@check("R42", "P2", "Factor bundle (jpfactor output)", "C:\\jpfactor\\out\\bundle is within 5 business days of the latest price date · at least 500 estimation days")
def r42(c):
    p = os.path.join(os.environ.get("JPFACTOR_BUNDLE", r"C:\jpfactor\out\bundle"), "meta.json")
    if not os.path.exists(p):
        return "FAIL", "no bundle"
    m = json.load(open(p, encoding="utf-8"))
    last = str(m.get("factor_last") or m.get("last_date") or m.get("asof") or "")[:10]
    if not last:
        return "FAIL", f"meta.json has no last date (keys: {list(m)[:8]})"
    s = bdays_stale(last, dt.date.fromisoformat(c.dates[-1]))
    nd = m.get("n_days")
    ok = s <= 5 and (nd or 0) >= 500
    return ("PASS" if ok else "FAIL"), f"bundle last date {last} ({s} business days before the latest price date) · {nd} estimation days (500 or more to pass) · {len(m.get('styles') or [])} styles"


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    fail_only = "--fail-only" in sys.argv
    c = Ctx()
    rows = []
    for rid, prio, title, need, fn in CHECKS:
        try:
            status, got = fn(c)
        except Exception as e:  # noqa: BLE001
            status, got = "ERROR", f"{type(e).__name__}: {e}"
        rows.append(dict(id=rid, prio=prio, title=title, need=need, status=status, got=got))
    n_pass = sum(r["status"] == "PASS" for r in rows)
    p0_fail = [r for r in rows if r["prio"] == "P0" and r["status"] != "PASS"]
    head = (f"BloombergDB audit  {dt.datetime.now():%Y-%m-%d %H:%M}  data_root={c.root}\n"
            f"active {c.n:,} names · prices {c.dates[0]} to {c.dates[-1]} ({len(c.dates)} business days) · PASS {n_pass}/{len(rows)}"
            f" · P0 not met {len(p0_fail)}")
    print(head)
    for r in rows:
        if fail_only and r["status"] == "PASS":
            continue
        print(f"  [{r['status']:5s}] {r['id']} {r['prio']}  {r['title']}\n          Actual:   {r['got']}\n          Required: {r['need']}")
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "db_audit.json"), "w", encoding="utf-8") as f:
        json.dump(dict(at=dt.datetime.now().isoformat(timespec="seconds"), root=c.root, n=c.n,
                       first=c.dates[0], last=c.dates[-1], rows=rows), f, ensure_ascii=False, indent=1)
    md = ["# BloombergDB audit results", "", "```", head, "```", "",
          "For the definition of each requirement and how to fix it, see the same ID in `docs\\DB_REQUIREMENTS.md`.", "",
          "| ID | Priority | Result | Item | Actual | Required |", "|---|---|---|---|---|---|"]
    md += [f"| {r['id']} | {r['prio']} | **{r['status']}** | {r['title']} | {r['got']} | {r['need']} |" for r in rows]
    with open(os.path.join(OUT, "db_audit.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"\n→ {os.path.join(OUT, 'db_audit.md')}")
    sys.exit(1 if p0_fail else 0)


if __name__ == "__main__":
    main()
