r"""Check that this machine's database satisfies the interface BasketLab is built on (docs\DATA_CONTRACT.md).

    python tools\check_contract.py            # table on screen + out\contract_check.md
    python tools\check_contract.py --quick    # skip the full engine load at the end

It calls every data-access function BasketLab uses, with the same arguments, and checks the shape, column names,
key format and units of what comes back. Read-only: no Bloomberg terminal needed, nothing is written to the database.
Use it first when the office database has been modified. tools\db_audit.py answers a different question
(is the data deep and wide enough); this one answers "does BasketLab understand what the database returns".

Exit code: 0 = all REQUIRED checks pass, 1 = at least one REQUIRED check fails.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import numpy as np
import pandas as pd

from equitylab.basket import engine
from equitylab.basket import extras
from equitylab.basket import factor
REQ, OPT = "REQUIRED", "OPTIONAL"
CHECKS = []
ANCHOR = "7203 JT Equity"            # Toyota: used for unit sanity checks


def check(cid, level, title, expect):
    def deco(fn):
        CHECKS.append((cid, level, title, expect, fn))
        return fn
    return deco


class Ctx:
    """Results of earlier calls, reused by later checks."""


C = Ctx()


def isodate(x) -> str:
    return str(x)[:10]


@check("C01", REQ, "Data-access module imports", "module named by env EQUITYLAB_DB_MODULE (default bloombergdb) is importable")
def c01():
    C.b = engine.db()
    C.root = engine.data_root()
    return True, f"{C.b.__name__} from {os.path.dirname(getattr(C.b, '__file__', '?'))} · data root {C.root}"


@check("C02", REQ, "get_universe()", "DataFrame with columns ticker, sec_code, name, segment (name_jp optional); ticker like '7203 JT Equity'")
def c02():
    u = C.b.get_universe()
    C.uni = u
    need = ["ticker", "sec_code", "name", "segment"]
    miss = [c for c in need if c not in u.columns]
    if miss:
        return False, f"missing columns {miss}; got {list(u.columns)}"
    tk = u["ticker"].astype(str)
    bad = int((~tk.str.match(r"^[0-9A-Z]{4,5} JT Equity$")).sum())
    seg = set(u["segment"].dropna().unique())
    odd = seg - {"Prime", "Standard", "Growth"}
    ok = len(u) >= 1000 and bad == 0 and u["ticker"].is_unique and ANCHOR in set(tk)
    note = f"{len(u):,} rows · segments {sorted(seg)}" + (f" · unexpected segment values {sorted(odd)} (shown as-is, market-segment benchmarks are skipped for them)" if odd else "")
    note += "" if "name_jp" in u.columns else " · no name_jp column (search by Japanese name is unavailable)"
    if bad:
        note += f" · {bad} tickers not in 'NNNN JT Equity' form"
    return ok, note


@check("C03", REQ, "scan_panel(tickers, 'close', adjust=True)", "DataFrame, rows = dates (ISO strings or timestamps, ascending), columns = tickers, split-adjusted close in JPY; >= 252 rows")
def c03():
    tks = list(C.uni["ticker"])
    t0 = time.time()
    p = C.b.scan_panel(tks, "close", adjust=True)
    C.close, C.sec_close = p, time.time() - t0
    dates = [isodate(d) for d in p.index]
    C.dates = dates
    ok = isinstance(p, pd.DataFrame) and dates == sorted(dates) and len(set(dates)) == len(dates) and ANCHOR in p.columns
    try:
        dt.date.fromisoformat(dates[-1])
    except ValueError:
        return False, f"index is not a date: {p.index[-1]!r}"
    px = float(p[ANCHOR].dropna().iloc[-1]) if ANCHOR in p.columns else float("nan")
    note = f"{p.shape[0]} days x {p.shape[1]:,} tickers · {dates[0]} to {dates[-1]} · {ANCHOR} last {px:,.1f} · {C.sec_close:.1f}s"
    if p.shape[0] < 252:
        return False, note + " · fewer than 252 days: risk, scenarios and the optimizer need a 250-day window"
    r = p[ANCHOR].pct_change().abs().max()
    if r > 0.6:
        note += f" · a daily move of {r:.0%} in {ANCHOR}: is the split adjustment applied?"
        ok = False
    return ok, note


@check("C04", REQ, "scan_panel(tickers, 'turnover')", "same shape as close; traded value in JPY (not thousands / millions, not share volume)")
def c04():
    t = C.b.scan_panel(list(C.close.columns), "turnover")
    C.turn = t
    if ANCHOR not in t.columns:
        return False, "anchor ticker missing"
    v = float(t[ANCHOR].dropna().tail(20).mean())
    cover = int(t.tail(20).notna().any().sum())
    ok = 1e10 < v < 1e12                     # Toyota trades roughly JPY 50-150bn a day
    return ok, f"{ANCHOR} 20d average {v / 1e9:,.1f} bn JPY (expected 10-1,000 bn) · {cover:,} tickers with data in the last 20 days"


@check("C05", REQ, "get_series(ids) — benchmark indices", "DataFrame with columns series_id, obs_date, value; 'TPX Index' present")
def c05():
    s = C.b.get_series(engine.BENCHES)
    miss = [c for c in ("series_id", "obs_date", "value") if c not in s.columns]
    if miss:
        return False, f"missing columns {miss}; got {list(s.columns)}"
    have = {k: (isodate(g["obs_date"].min()), isodate(g["obs_date"].max()), len(g)) for k, g in s.groupby("series_id")}
    C.series_have = have
    absent = [k for k in engine.BENCHES if k not in have]
    note = " · ".join(f"{k} to {v[1]}" for k, v in have.items())
    if absent:
        note += f" · absent (those benchmarks will not be offered): {absent}"
    return "TPX Index" in have, note


@check("C06", OPT, "get_series(ids) — scenario drivers", "USDJPY Curncy, GTJPY10Y Govt (yield in %), SPX Index, NDX Index, CL1 Comdty")
def c06():
    s = C.b.get_series(extras.MACRO_IDS)
    have = {k: (isodate(g["obs_date"].max()), len(g), float(g.sort_values("obs_date")["value"].iloc[-1])) for k, g in s.groupby("series_id")}
    absent = [k for k in extras.MACRO_IDS if k not in have]
    note = " · ".join(f"{k} {v[2]:,.2f} ({v[0]})" for k, v in have.items())
    y = have.get("GTJPY10Y Govt")
    ok = not absent
    if y and not (0 < abs(y[2]) < 20):
        ok, note = False, note + " · JGB yield should be in percent (e.g. 2.73)"
    if absent:
        note += f" · absent (those scenario rows are dropped): {absent}"
    last = C.dates[-1]
    stale = [k for k, v in have.items() if (dt.date.fromisoformat(last) - dt.date.fromisoformat(v[0])).days > 10]
    if stale:
        ok, note = False, note + f" · stale by more than 10 days vs prices: {stale}"
    return ok, note


@check("C07", REQ, "get_point(tickers, field) — market cap", "dict {ticker: number}; CUR_MKT_CAP in JPY (not millions)")
def c07():
    tks = list(C.close.columns)
    d = C.b.get_point(tks, "CUR_MKT_CAP")
    if not isinstance(d, dict):
        return False, f"expected dict, got {type(d).__name__}"
    v = d.get(ANCHOR)
    n = sum(1 for x in d.values() if x is not None)
    C.n_mcap = n
    ok = v is not None and 1e13 < float(v) < 1e14 and n >= 1000
    return ok, f"{ANCHOR} = {float(v) / 1e12:,.1f} tn JPY (expected 10-100 tn) · {n:,} of {len(tks):,} tickers have a value"


@check("C08", OPT, "get_point — quotes, valuation, sector", "PX_BID / PX_ASK (JPY), PX_TO_BOOK_RATIO, PE_RATIO (x), EQY_DVD_YLD_IND (percent), INDUSTRY_SECTOR (text)")
def c08():
    tks = list(C.close.columns)
    out, ok = [], True
    got = {f: C.b.get_point(tks, f) for f in ("PX_BID", "PX_ASK", "PX_TO_BOOK_RATIO", "PE_RATIO", "EQY_DVD_YLD_IND", "INDUSTRY_SECTOR")}
    for f, d in got.items():
        n = sum(1 for x in d.values() if x is not None)
        out.append(f"{f} {n:,}")
        ok = ok and n >= 1000
    bid, ask = got["PX_BID"].get(ANCHOR), got["PX_ASK"].get(ANCHOR)
    if bid is None or ask is None or not (0 < float(bid) <= float(ask)):
        ok = False
        out.append(f"bid/ask for {ANCHOR} look wrong: {bid} / {ask}")
    dy = [float(x) for x in got["EQY_DVD_YLD_IND"].values() if isinstance(x, (int, float))]
    if dy and not (0.5 < float(np.median(dy)) < 8):
        ok = False
        out.append(f"dividend yield median {np.median(dy):.3f}: expected percent (about 2-3)")
    if not isinstance(got["INDUSTRY_SECTOR"].get(ANCHOR), str):
        ok = False
        out.append("INDUSTRY_SECTOR should be text")
    return ok, "coverage: " + " · ".join(out) + " · names without a quote use the median spread; names without valuation are left out of P/B, P/E, yield averages"


@check("C18", OPT, "Quote quality — PX_BID / PX_ASK taken during trading hours",
       "spread of the 100 largest names: median under 10 bp; mid within 1.5% of the last close (median); Toyota under 8 bp")
def c18():
    tks = list(C.close.columns)
    bid, ask, cap = (pd.to_numeric(pd.Series(C.b.get_point(tks, f)), errors="coerce") for f in ("PX_BID", "PX_ASK", "CUR_MKT_CAP"))
    q = pd.DataFrame(dict(bid=bid, ask=ask, cap=cap, last=C.close.ffill().iloc[-1])).dropna(subset=["bid", "ask"])
    q = q[(q["bid"] > 0) & (q["ask"] >= q["bid"])]
    if len(q) < 100:
        return False, f"only {len(q)} usable quotes"
    q["mid"] = (q["bid"] + q["ask"]) / 2
    q["bp"] = (q["ask"] - q["bid"]) / q["mid"] * 1e4
    top = q.sort_values("cap", ascending=False).head(100)
    med_top, med_all = float(top["bp"].median()), float(q["bp"].median())
    off = float((q["mid"] / q["last"] - 1).abs().median() * 100)
    anchor = float(q["bp"].get(ANCHOR, float("nan")))
    ok = med_top < 10 and off < 1.5 and anchor < 8
    note = (f"100 largest: median {med_top:.1f} bp · all {len(q):,} quotes: median {med_all:.1f} bp · {ANCHOR} {anchor:.1f} bp · "
            f"mid vs last close ({C.dates[-1]}): median gap {off:.2f}%")
    if not ok:
        note += (" · the quotes look like a snapshot taken while the market was closed (holiday, before the open or after the close): "
                 "the half spread in the cost estimate is overstated. Store PX_BID / PX_ASK from a snapshot taken during continuous trading "
                 "on the same day as the last close")
    return ok, note


@check("C09", OPT, "fundamental_factors()", "DataFrame with ticker, roe (percent), pbr, per")
def c09():
    ff = C.b.fundamental_factors()
    miss = [c for c in ("ticker", "roe", "pbr", "per") if c not in ff.columns]
    if miss:
        return False, f"missing columns {miss}; ROE and the fallbacks for P/B, P/E will be blank"
    r = pd.to_numeric(ff["roe"], errors="coerce").dropna()
    ok = len(ff) >= 1000 and 2 < float(r.median()) < 20
    return ok, f"{len(ff):,} rows · ROE median {float(r.median()):.1f} (expected percent, about 8)"


@check("C10", OPT, "get_index_members('TPX Index')", "list of tickers (only used when no weight file is available)")
def c10():
    m = list(C.b.get_index_members("TPX Index"))
    ok = len(m) >= 1500 and all(str(x).endswith(" JT Equity") for x in m[:50])
    return ok, f"{len(m):,} members"


@check("C11", REQ, "status()", "dict with daily_latest, daily_rows, point_rows (used as the cache key: when they change the panel is rebuilt)")
def c11():
    st = C.b.status()
    miss = [k for k in ("daily_latest", "daily_rows", "point_rows") if k not in st]
    if miss:
        return False, f"missing keys {miss}; without them the on-disk cache never refreshes (start with --reload every time)"
    ok = isodate(st["daily_latest"]) == C.dates[-1]
    return ok, f"daily_latest {st['daily_latest']} (panel last date {C.dates[-1]}) · daily_rows {st['daily_rows']:,} · point_rows {st['point_rows']:,}"


@check("C12", REQ, "TOPIX weights: ref\\topixweight_YYYYMMDD.csv", "JPX published file, 6 columns (date, name, code, sector, weight like 0.03%, size segment), cp932 or UTF-8")
def c12():
    rd = engine.ref_dir()
    files = sorted(glob.glob(os.path.join(rd, "topixweight_*.csv")))
    if not files:
        jm = sorted(glob.glob(os.path.join(rd, "jpx_master_*.csv")))
        return (False, f"no topixweight_*.csv in {rd}" + (" (jpx_master found: weights come from index_shares if C13 passes)" if jm else " — TOPIX weights fall back to plain market cap of the index members, which is crude"))
    tw = engine._read_topix_weights(rd)
    asof = tw.attrs.get("asof", "")
    codes = set(str(c).upper() for c in tw["code"])
    uni_codes = set(str(c).upper() for c in C.uni["sec_code"].dropna())
    hit = len(codes & uni_codes)
    age = (dt.date.fromisoformat(C.dates[-1]) - dt.date(int(asof[:4]), int(asof[4:6]), int(asof[6:8]))).days if len(asof) == 8 else None
    ok = len(tw) >= 1500 and hit / max(1, len(tw)) > 0.98 and 0.9 < float(tw["w"].sum()) < 1.1
    note = f"{os.path.basename(files[-1])} · {len(tw):,} rows · weights sum {float(tw['w'].sum()):.3f} · {hit:,} codes found in the universe · as of {asof}"
    if age is not None and age > 45:
        note += f" · {age} days older than the latest price (weights are drifted by price, but constituent changes since then are missed)"
    return ok, note


@check("C13", OPT, "Listed-company master: ref\\jpx_master_YYYYMMDD.csv", "code, name_jp, sector33, size, index_shares — gives TSE-33 sectors to non-TOPIX names and exact daily TOPIX weights")
def c13():
    rd = engine.ref_dir()
    jm = engine._read_jpx_master(rd)
    if not len(jm):
        return False, f"not present in {rd}: non-TOPIX names show Bloomberg sectors instead of TSE-33, and TOPIX weights use the published file (rounded to 0.01%)"
    n_sh = int((jm["index_shares"] > 0).sum())
    return n_sh >= 500, f"{len(jm):,} rows · index_shares for {n_sh:,} names · as of {jm.attrs.get('asof', '?')}"


@check("C14", OPT, "Shared baskets directory", "<data root>\\..\\baskets\\*.csv with a code column (optional: shares / weight / notional)")
def c14():
    p = os.path.join(os.path.dirname(C.root.rstrip("\\/")), "baskets")
    n = len(glob.glob(os.path.join(p, "*.csv"))) if os.path.isdir(p) else 0
    return n > 0, f"{p}: {n} csv" if os.path.isdir(p) else f"{p} does not exist (only BasketLab's own baskets\\ folder is used)"


@check("C15", OPT, "Factor model bundle", "directory with meta.json, exposures_latest.csv, factor_cov_annual.csv, factor_returns.csv, specific_risk.csv, exposures_recent.parquet")
def c15():
    b = factor.bundle_dir()
    need = ["meta.json", "exposures_latest.csv", "factor_cov_annual.csv", "factor_returns.csv", "specific_risk.csv", "exposures_recent.parquet"]
    if not os.path.isdir(b):
        return False, (f"{b} does not exist. BasketLab runs without it: the Exposure tab shows 9 simple z-scores, and factor risk decomposition "
                       "and return attribution are not shown. Build it with jpfactor (docs\\DATA_CONTRACT.md section 6) or point env BASKETLAB_FACTOR_DIR at it")
    miss = [f for f in need if not os.path.isfile(os.path.join(b, f))]
    if miss:
        return False, f"{b}: missing {miss}"
    with open(os.path.join(b, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    mk = [k for k in ("styles", "industries", "n_days", "factor_first", "factor_last") if k not in meta]
    ex = pd.read_csv(os.path.join(b, "exposures_latest.csv"), dtype={"Code": str}, nrows=5)
    cov = pd.read_csv(os.path.join(b, "factor_cov_annual.csv"), index_col=0)
    fr = pd.read_csv(os.path.join(b, "factor_returns.csv"), index_col=0)
    probs = []
    if mk:
        probs.append(f"meta.json lacks {mk}")
    if "Code" not in ex.columns or "IND" not in ex.columns:
        probs.append("exposures_latest.csv needs columns Code and IND")
    no_cov = [s for s in meta.get("styles", []) if s not in cov.columns]
    if no_cov:
        probs.append(f"styles missing from the covariance: {no_cov}")
    last = isodate(fr.index[-1])
    lag = sum(1 for d in C.dates if d > last)
    overlap = len(set(isodate(d) for d in fr.index) & set(C.dates))
    note = f"{b} · built {meta.get('built_at', '?')} · {len(meta.get('styles', []))} styles, {len(meta.get('industries', []))} industries · factor returns {isodate(fr.index[0])} to {last} ({len(fr)} days, {overlap} overlap the price panel)"
    if lag > 5:
        probs.append(f"bundle is {lag} business days older than the price panel — rebuild it")
    if overlap < 20:
        probs.append("fewer than 20 factor-return days overlap the price panel: return attribution will be empty")
    if int(meta.get("n_days") or len(fr)) < factor.MIN_DAYS_OK:
        note += f" · estimated on fewer than {factor.MIN_DAYS_OK} days: the screen marks it 'Indicative'"
    return (not probs), note + ("" if not probs else " · " + " · ".join(probs))


@check("C17", OPT, "Sector classification", "every name carries a TSE-33 sector (or is marked 'Not in TSE-33'); none falls back to a Bloomberg sector")
def c17():
    d = engine.load()
    st = engine.sector_stats()
    by = " · ".join(f"{b['src']} {b['n']:,} ({b['mcap_pct']}% of mkt cap)" for b in st["by"])
    bad = [b for b in st["by"] if b["src"] in ("bloomberg", "none")]
    n_bad = sum(b["n"] for b in bad)
    topix_bad = int(sum(1 for i in range(d.N) if d.in_topix[i] and d.sector[i] not in engine.TSE33))
    note = (f"TSE-33 for {st['n33']:,} of {st['n']:,} names ({st['mcap33_pct']}% of market cap) · not classified by JPX: {st['not_classified']} · sources: {by}"
            + (f" · seed file {st['seed']}" if st["seed"] else " · no seed file"))
    if n_bad:
        note += f" · {n_bad} names fall back to Bloomberg sectors or have none, e.g. {st['non33'][:4]}: add them to ref\\jpx_master or refresh the seed (docs\\MAINTENANCE.md)"
    if topix_bad:
        note += f" · {topix_bad} TOPIX constituents without a TSE-33 sector"
    # Do the sources agree where they overlap? (names whose sector came from a JPX file vs the bundle / seed)
    fb, agree, differ = getattr(d, "sector_fb", {}), 0, []
    for i, c in enumerate(d.code):
        if d.sector_src[i] in ("jpx_master", "topix_csv") and c.upper() in fb:
            other = engine.sector_en(fb[c.upper()][0])
            if other == d.sector[i]:
                agree += 1
            elif other in engine.TSE33:
                differ.append(f"{c} {d.sector[i]} vs {other} ({fb[c.upper()][1]})")
    note += f" · JPX files vs bundle/seed on the {agree + len(differ):,} names both cover: {agree:,} agree, {len(differ)} differ"
    if differ:
        note += f" e.g. {differ[:3]} — the bundle or seed is out of date for these (the JPX file wins on screen; the factor model's industry does not)"
    return (n_bad == 0 and topix_bad == 0 and len(differ) <= 5), note


@check("C16", REQ, "Engine end-to-end", "engine.load() works on this database and a TOPIX replica gives beta 1, TE 0, zero active weights")
def c16():
    t0 = time.time()
    d = engine.load(force=True)
    sec = time.time() - t0
    pos = [[c, float(w)] for c, w in zip(d.code, d.bw) if w > 0]
    if len(pos) < 100:
        return False, f"only {len(pos)} names carry a TOPIX weight (source: {d.bw_src})"
    r = engine.analyze(dict(positions=pos, unit="weight", notional=1e11))
    k = r["kpi"]
    ok = abs(k["beta"] - 1) < 0.02 and k["te"] < 0.05 and k["active_share"] < 0.5
    fm = "factor model loaded" if factor.FM is not None else f"no factor model ({factor.ERR})"
    return ok, (f"load {sec:.1f}s · {d.N:,} names x {d.T} days · as of {d.asof} · TOPIX weights from {d.bw_src} ({int(d.in_topix.sum()):,} names) · "
                f"replica beta {k['beta']} TE {k['te']} active share {k['active_share']} · {len(d.bench_list)} benchmarks · {len(d.macro)} scenario drivers · {fm}")


@check("C19", OPT, "Stock panel history (read per name, on demand)",
       "get_prices (open/high/low/close/volume, split-adjusted), get_fundamentals (JPY millions), get_estimates fperiod 1BF and 2BF, "
       "get_events dividend / buyback, get_series for the 33 TOPIX sector indices")
def c19():
    if not getattr(engine.D, "tickers", None):
        engine.load()
    d = engine.D
    i = d.tickers.index(ANCHOR) if ANCHOR in d.tickers else 0
    x = engine.stock_extra(i)
    out, ok = [], True
    for key, label in (("ohlc", "bars"), ("fund", "quarterly results"), ("est", "consensus"), ("div", "dividends"), ("buyback", "buybacks")):
        got = x.get(key)
        ok = ok and bool(got)
        n = int(np.isfinite(got["high"]).sum()) if key == "ohlc" and got else len(got.get("1BF", {}).get("dates", [])) if key == "est" and got else len(got or [])
        out.append(f"{label} {n if got else 'missing'}")
    fd = x.get("fund") or []
    sales = next((r["sales"] for r in reversed(fd) if r.get("sales")), None)
    if sales is not None and not (1e6 < sales < 1e8):                 # Toyota's quarterly sales are about 12,000,000 (JPY millions)
        ok = False
        out.append(f"{ANCHOR} quarterly sales {sales:,.0f}: expected JPY millions (about 12,000,000)")
    have = [s for s in engine.SECTOR_INDEX if engine.sector_index(s) is not None]
    ok = ok and len(have) == len(engine.SECTOR_INDEX)
    miss = [engine.SECTOR_INDEX[s] for s in engine.SECTOR_INDEX if s not in have]
    return ok, (f"{d.tickers[i]}: " + " · ".join(out) + f" · sector indices {len(have)}/{len(engine.SECTOR_INDEX)}" + (f" (missing {', '.join(miss[:6])})" if miss else "")
                + " · a missing piece only hides that section of the stock panel; without a sector index the sector line is built from the constituents")


def main():
    ap = argparse.ArgumentParser(description="Check the database interface BasketLab depends on")
    ap.add_argument("--quick", action="store_true", help="skip the checks that load the engine (C16, C19)")
    ap.add_argument("--out", default=os.path.join(HERE, "out", "contract_check.md"))
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    rows, blocked = [], False
    for cid, level, title, expect, fn in CHECKS:
        if a.quick and cid in ("C16", "C19"):
            continue
        if blocked and cid not in ("C01",):
            rows.append((cid, level, "SKIP", title, expect, "skipped: an earlier required check failed"))
            continue
        try:
            ok, note = fn()
            res = "PASS" if ok else ("FAIL" if level == REQ else "WARN")
        except Exception as e:                       # a missing function or an unexpected shape lands here
            res, note = ("FAIL" if level == REQ else "WARN"), f"{type(e).__name__}: {e} | {traceback.format_exc().strip().splitlines()[-2].strip()}"
        if res == "FAIL" and cid in ("C01", "C02", "C03"):
            blocked = True
        rows.append((cid, level, res, title, expect, note))
        print(f"{cid} {res:4} {level:8} {title}\n      {note}")
    n_fail = sum(1 for r in rows if r[2] in ("FAIL", "SKIP") and r[1] == REQ)
    n_warn = sum(1 for r in rows if r[2] == "WARN")
    verdict = "READY: every required check passes" if n_fail == 0 else f"NOT READY: {n_fail} required check(s) fail"
    print(f"\n{verdict}; {n_warn} optional check(s) with warnings")
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(f"# BasketLab data contract check\n\nRun {dt.datetime.now():%Y-%m-%d %H:%M} · module `{os.environ.get('BASKETLAB_DB_MODULE') or 'bloombergdb'}` · **{verdict}**; {n_warn} optional warning(s).\n\n")
        f.write("| ID | Level | Result | Check | Expected | Found |\n|---|---|---|---|---|---|\n")
        for r in rows:
            f.write("| " + " | ".join(str(x).replace("|", "/").replace("\n", " ") for x in r) + " |\n")
    print(a.out)
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
