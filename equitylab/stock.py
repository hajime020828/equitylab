"""Everything the screen shows for one stock, assembled from the archive (sources.py) and the collected data (store.py).

All time series are returned on one calendar (`cal`): the price dates, followed by any later dates on which
supply-and-demand data exists. Share counts are put on the latest split basis (the same factor as the prices).
"""
from __future__ import annotations

import bisect
import datetime as dt
import gzip
import json
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor

from . import bbg as B
from . import fundamentals as FD
from . import sources as S
from . import collected as store
from . import tech as T
from . import valuation as V
_uni: dict | None = None
_topix: dict | None = None
_cache: dict = {}
_lock = threading.Lock()
_gz: OrderedDict[str, tuple] = OrderedDict()                   # code -> (store version, compressed JSON), least recently used first
_building: dict[tuple, Future] = {}                            # pages being built now, so that two requests share one build
# The reads behind one page do not depend on each other and mostly wait for the disk, so they run side by side.
_io = ThreadPoolExecutor(8, thread_name_prefix="io")
GZ_MAX = 200                                                   # about 0.4 MB each
_status: tuple | None = None
STATUS_SEC = 30


def universe() -> list[dict]:
    global _uni
    if _uni is None:
        _uni = {u["code"]: u for u in (S.universe() if S.jq_available() else B.universe())}
    return list(_uni.values())


def _meta(code: str) -> dict | None:
    universe()
    return _uni.get(code)


def _tpx() -> dict:
    global _topix
    if _topix is None:
        _topix = S.topix() if S.jq_available() else B.topix()
    return _topix


class _Adj:
    """Split factor by date: price_adj = price * f(date), shares_adj = shares / f(date)."""

    def __init__(self, dates: list[str], cf: list[float]):
        self.d, self.cf = dates, cf

    def __call__(self, date: str | None) -> float:
        if not date or not self.d:
            return 1.0
        i = bisect.bisect_right(self.d, date) - 1
        return self.cf[i] if i >= 0 else self.cf[0]


def _r(x, n=4):
    return round(x, n) if x is not None else None


# ── short positions ──────────────────────────────────────────────────────────────────────────────────
# A position of 0.5% or more is reported again only when it changes, and a holder that renames itself or merges
# never files the report that would close the old name. A report with no successor is counted for this many days.
STALE_DAYS = 365
_NOISE = re.compile(r"[\s.,]+")


def _hkey(seller: str, fund: str) -> str:
    return _NOISE.sub(" ", seller).strip().upper() + ("|" + _NOISE.sub(" ", fund).strip().upper() if fund else "")


def _short_rows(code: str) -> list[dict]:
    out: dict = {}
    if S.jq_available():
        for r in S.jq("""select DiscDate, CalcDate, SSName, FundName, ShrtPosToSO, ShrtPosShares, PrevRptDate, PrevRptRatio
                         from eq_short_sale_report where Code = ?""", [code + "0"]):
            fund = "" if (r[3] or "").strip() in ("-", "N/A", "") else r[3].strip()
            row = dict(disc=S.iso(r[0]), calc=S.iso(r[1]), seller=(r[2] or "").strip(), fund=fund, ratio=S.num(r[4]),
                       shares=S.num(r[5]), prev_date=S.iso(r[6]), prev_ratio=S.num(r[7]))
            out[(row["calc"], _hkey(row["seller"], fund))] = row
    for r in store.q("SELECT disc_date, calc_date, seller, fund, ratio, shares, prev_date, prev_ratio FROM short_pos WHERE code=?", (code,)):
        row = dict(disc=r[0], calc=r[1], seller=r[2], fund=r[3] or "", ratio=r[4], shares=r[5], prev_date=r[6], prev_ratio=r[7])
        out[(row["calc"], _hkey(row["seller"], row["fund"]))] = row
    return sorted((r for r in out.values() if r["calc"] and r["ratio"] is not None), key=lambda r: (r["calc"], r["disc"] or ""))


def _short(rows: list[dict], cal: list[str], adj: _Adj) -> dict:
    n = len(cal)
    total = [None] * n
    count = [None] * n
    if not rows:
        return dict(total=total, n=count, holders=[], reports=[], lines=[])
    hold: dict[str, dict] = {}
    ev_i = 0
    cur: dict[str, tuple] = {}                                  # holder -> (ratio, last calendar index it counts for)
    first_i = bisect.bisect_left(cal, rows[0]["calc"])
    hist: dict[str, list] = {}
    for i in range(first_i, n):
        while ev_i < len(rows) and rows[ev_i]["calc"] <= cal[i]:
            r = rows[ev_i]
            k = _hkey(r["seller"], r["fund"])
            ratio = round(r["ratio"], 5)
            h = hold.setdefault(k, dict(key=k, name=r["seller"], fund=r["fund"], first=r["calc"], peak=0.0, peak_date=r["calc"]))
            h.update(name=r["seller"], last=r["calc"], disc=r["disc"], ratio=ratio, shares=_r((r["shares"] or 0) / adj(r["calc"]), 0),
                     prev_ratio=_r(r["prev_ratio"], 5), prev_date=r["prev_date"])
            if ratio > h["peak"]:
                h["peak"], h["peak_date"] = ratio, r["calc"]
            # a report counts until the next one from the same holder, or for STALE_DAYS when none follows
            until = bisect.bisect_right(cal, (dt.date.fromisoformat(r["calc"]) + dt.timedelta(days=STALE_DAYS)).isoformat()) - 1
            if ratio >= 0.005:
                cur[k] = (ratio, until)
            else:
                cur.pop(k, None)
            hist.setdefault(k, []).append((i, ratio, until))
            ev_i += 1
        live = [v[0] for v in cur.values() if v[1] >= i]
        total[i] = round(sum(live), 5)
        count[i] = len(live)
    last_day = dt.date.fromisoformat(cal[-1])
    for h in hold.values():
        h["stale"] = h["ratio"] >= 0.005 and (last_day - dt.date.fromisoformat(h["last"])).days > STALE_DAYS
        h["active"] = h["ratio"] >= 0.005 and not h["stale"]
    holders = sorted(hold.values(), key=lambda h: (not h["active"], -h["ratio"] if h["active"] else 0, -int(h["last"].replace("-", ""))))
    lines = []
    for h in [h for h in holders if h["active"]][:6]:
        arr = [None] * n
        pts = hist[h["key"]]
        for j, (i0, ratio, until) in enumerate(pts):
            i1 = min(pts[j + 1][0] if j + 1 < len(pts) else n, until + 1)
            if ratio >= 0.005:
                for i in range(i0, i1):
                    arr[i] = ratio
        lines.append(dict(name=h["name"] + (f" ({h['fund']})" if h["fund"] else ""), data=arr))
    reports = [dict(calc=r["calc"], disc=r["disc"], name=r["seller"], fund=r["fund"], ratio=_r(r["ratio"], 5),
                    shares=_r((r["shares"] or 0) / adj(r["calc"]), 0), prev_ratio=_r(r["prev_ratio"], 5), prev_date=r["prev_date"])
               for r in reversed(rows[-60:])]
    return dict(total=total, n=count, holders=holders[:80], reports=reports, lines=lines, n_reports=len(rows), first=rows[0]["calc"])


# ── margin, JSF, short-sale share, flags ─────────────────────────────────────────────────────────────
def _margin(code: str) -> dict[str, tuple]:
    out = {}
    if S.jq_available():
        for r in S.jq("""select Date, ShrtVol, LongVol, ShrtNegVol, ShrtStdVol, LongNegVol, LongStdVol
                         from eq_margin_interest where Code = ? order by Date""", [code + "0"]):
            out[S.iso(r[0])] = tuple(S.num(x) for x in r[1:])
    for r in store.q("SELECT date, short, long, short_neg, short_std, long_neg, long_std FROM margin WHERE code=? ORDER BY date", (code,)):
        out[r[0]] = tuple(r[1:])
    return out


def _jsf(code: str) -> tuple[dict, dict]:
    bal, fee = {}, {}
    if S.jq_available():
        for r in S.jq("""select AppDate, LoanOutVo, StockOutVo, NetVo, LoanNewVo, StockNewVo from jsf_zandaka
                         where Code = ? and Exchange like '東証%' order by AppDate, Status""", [code]):
            bal[S.iso(r[0])] = tuple(S.num(x) for x in r[1:])
        for r in S.jq("select AppDate, TodayRate, TodayDays, StockExcessVo, MaxRate from jsf_shina where Code = ? and Exchange like '東証%'", [code]):
            fee[S.iso(r[0])] = tuple(S.num(x) for x in r[1:])
    for r in store.q("SELECT date, loan_out, stock_out, net, loan_new, stock_new FROM jsf_balance WHERE code=?", (code,)):
        bal[r[0]] = tuple(r[1:])
    for r in store.q("SELECT date, rate, days, excess, max_rate FROM jsf_fee WHERE code=?", (code,)):
        fee[r[0]] = tuple(r[1:])
    return bal, fee


def _short_share(code: str) -> dict[str, float]:
    """Short sales (non-margin short + new margin sales) as a share of the day's sell value. Archive only."""
    if not S.jq_available():
        return {}
    out = {}
    for d, long_sell, short_no_mrgn, mrgn_new, mrgn_close in S.jq(
            "select Date, LongSellVa, ShrtNoMrgnVa, MrgnSellNewVa, MrgnSellCloseVa from eq_breakdown where Code = ? order by Date", [code + "0"]):
        tot = sum(S.num(x) or 0 for x in (long_sell, short_no_mrgn, mrgn_new, mrgn_close))
        if tot > 0:
            out[S.iso(d)] = ((S.num(short_no_mrgn) or 0) + (S.num(mrgn_new) or 0)) / tot
    return out


_FLAG_COLS = (("PR_DailyPublication", "Daily publication (TSE)"), ("PR_Restricted", "Margin regulation (TSE)"),
              ("PR_RestrictedByJSF", "Restricted by JSF"), ("PR_PrecautionByJSF", "Caution by JSF"), ("PR_Monitoring", "Monitoring (TSE)"))
_KIND_EN = {"daily_pub": "Daily publication (TSE)", "margin_reg": "Margin regulation (TSE)", "jsf_restrict": "JSF restriction"}


def _flags(code: str) -> dict:
    hist = []
    if S.jq_available():
        rows = S.jq_dicts(f"select PubDate, {', '.join(c for c, _ in _FLAG_COLS)} from eq_margin_alert where Code = ? order by PubDate", [code + "0"])
        for col, label in _FLAG_COLS:                          # a row exists only on days when some flag is set
            start = prev = None
            for r in rows:
                if str(r[col]) != "1":
                    continue
                d = S.iso(r["PubDate"])
                if start is not None and (dt.date.fromisoformat(d) - dt.date.fromisoformat(prev)).days > 10:
                    hist.append(dict(kind=label, start=start, end=prev))
                    start = None
                if start is None:
                    start = d
                prev = d
            if start is not None:
                hist.append(dict(kind=label, start=start, end=prev))
    now = []
    for kind in _KIND_EN:
        snap = store.q("SELECT max(snap_date) FROM flag WHERE kind=?", (kind,))[0][0]
        if snap:
            for r in store.q("SELECT since, detail, basis FROM flag WHERE kind=? AND snap_date=? AND code=?", (kind, snap, code)):
                now.append(dict(kind=_KIND_EN[kind], since=r[0], detail=r[1], basis=r[2], snap=snap))
    hist.sort(key=lambda h: h["start"], reverse=True)
    return dict(now=now, history=hist[:40])


# ── financials (earnings summaries) ──────────────────────────────────────────────────────────────────
_FIN = ["DiscDate", "DocType", "CurPerType", "CurPerEn", "CurFYEn", "NxtFYEn", "DiscTime", "Sales", "OP", "OdP", "NP", "EPS", "TA", "Eq", "EqAR", "BPS",
        "CFO", "CFI", "CFF", "CashEq", "DivAnn", "FDivAnn", "NxFDivAnn", "FSales", "FOP", "FOdP", "FNP", "FEPS",
        "NxFSales", "NxFOP", "NxFOdP", "NxFNp", "NxFEPS", "ShOutFY", "TrShFY", "NCSales", "NCOP", "NCNP", "NCEPS", "NCTA", "NCEq", "NCBPS"]
_QN = {"1Q": 1, "2Q": 2, "3Q": 3, "FY": 4}


def _financials(code: str, adj: _Adj) -> dict:
    return _fin_build(S.jq_dicts(f"select {', '.join(_FIN)} from fin_summary where Code = ? order by DiscDate, DiscTime", [code + "0"]), adj)


def _fin_build(rows: list[dict], adj) -> dict:
    """The financials block from one name's earnings-summary rows (oldest first). Also used by the screener, which
    passes the last few years only: the latest year, the forecast and the share count come out the same."""
    for r in rows:
        for k in ("DiscDate", "CurPerEn", "CurFYEn", "NxtFYEn"):
            r[k] = S.iso(r[k])
        r["DiscTime"] = str(r.get("DiscTime") or "")[:5]
        for k in _FIN[7:]:
            r[k] = S.num(r[k])
        for k, nc in (("Sales", "NCSales"), ("OP", "NCOP"), ("NP", "NCNP"), ("EPS", "NCEPS"), ("TA", "NCTA"), ("Eq", "NCEq"), ("BPS", "NCBPS")):
            if r[k] is None:
                r[k] = r[nc]
    stm: dict = {}
    for r in rows:
        if "FinancialStatements" not in (r["DocType"] or "") or r["CurPerType"] not in _QN or not r["CurFYEn"]:
            continue
        key = (r["CurFYEn"], r["CurPerType"])
        old = stm.get(key)
        if old and "_Consolidated_" in old["DocType"] and "_Consolidated_" not in r["DocType"]:
            continue                                             # keep the consolidated figures when both exist
        stm[key] = r
    gaap = next((r["DocType"].rsplit("_", 1)[-1] for r in reversed(rows) if "FinancialStatements" in (r["DocType"] or "")), "")

    def ps(r, k):                                               # per-share value on today's split basis
        return _r(r[k] * adj(r["DiscDate"]), 2) if r.get(k) is not None else None

    annual = []
    for (fy, q), r in sorted(stm.items()):
        if q != "FY":
            continue
        prev = stm.get((f"{int(fy[:4]) - 1}{fy[4:]}", "FY"))
        avg_eq = (r["Eq"] + prev["Eq"]) / 2 if r["Eq"] and prev and prev["Eq"] else r["Eq"]
        annual.append(dict(fy=fy, disc=r["DiscDate"], sales=r["Sales"], op=r["OP"], odp=r["OdP"], np=r["NP"], eps=ps(r, "EPS"), bps=ps(r, "BPS"),
                           ta=r["TA"], eq=r["Eq"], eq_ratio=r["EqAR"], cfo=r["CFO"], cfi=r["CFI"],
                           fcf=(r["CFO"] + r["CFI"]) if r["CFO"] is not None and r["CFI"] is not None else None,
                           dps=ps(r, "DivAnn"), roe=_r(r["NP"] / avg_eq, 4) if r["NP"] is not None and avg_eq else None,
                           payout=_r(r["DivAnn"] / r["EPS"], 4) if r["DivAnn"] is not None and r["EPS"] and r["EPS"] > 0 else None,
                           sales_yoy=_r(r["Sales"] / prev["Sales"] - 1, 4) if prev and prev["Sales"] and r["Sales"] is not None and prev["Sales"] > 0 else None,
                           op_yoy=_r(r["OP"] / prev["OP"] - 1, 4) if prev and prev["OP"] and r["OP"] is not None and prev["OP"] > 0 else None))
    alone: dict = {}
    for (fy, q), r in stm.items():                              # quarter alone = cumulative minus the previous cumulative
        qn = _QN[q]
        prev = stm.get((fy, {2: "1Q", 3: "2Q", 4: "3Q"}.get(qn))) if qn > 1 else None
        if qn > 1 and not prev:
            continue
        vals = {}
        for k in ("Sales", "OP", "NP"):
            vals[k] = None if r[k] is None or (prev and prev[k] is None) else r[k] - (prev[k] if prev else 0)
        alone[(fy, qn)] = dict(fy=fy, q=qn, end=r["CurPerEn"], disc=r["DiscDate"], sales=vals["Sales"], op=vals["OP"], np=vals["NP"])
    quarterly = []
    for (fy, qn), a in sorted(alone.items(), key=lambda kv: (kv[1]["end"] or "", kv[0])):
        b = alone.get((f"{int(fy[:4]) - 1}{fy[4:]}", qn))
        for k in ("sales", "op", "np"):
            a[k + "_yoy"] = _r(a[k] / b[k] - 1, 4) if b and a[k] is not None and b[k] and b[k] > 0 else None
        a["margin"] = _r(a["op"] / a["sales"], 4) if a["op"] is not None and a["sales"] else None
        quarterly.append(a)

    fc = []                                                      # company forecasts: (disclosed, fiscal year end, figures)
    for r in rows:
        for fy, keys in ((r["CurFYEn"], ("FSales", "FOP", "FOdP", "FNP", "FEPS", "FDivAnn")), (r["NxtFYEn"], ("NxFSales", "NxFOP", "NxFOdP", "NxFNp", "NxFEPS", "NxFDivAnn"))):
            v = [r[k] for k in keys]
            if fy and any(x is not None for x in v[:5]):
                fc.append(dict(disc=r["DiscDate"], fy=fy, sales=v[0], op=v[1], odp=v[2], np=v[3], eps=_r(v[4] * adj(r["DiscDate"]), 2) if v[4] is not None else None,
                               dps=_r(v[5] * adj(r["DiscDate"]), 2) if v[5] is not None else None,
                               doc="revision" if "Revision" in (r["DocType"] or "") else r["CurPerType"] or ""))
    track = []                                                   # per fiscal year: first forecast, last forecast, result
    by_fy: dict = {}
    for f in fc:
        by_fy.setdefault(f["fy"], []).append(f)
    fy_max = max(by_fy, default="")
    for fy in sorted(k for k in by_fy if int(k[:4]) > int(fy_max[:4]) - 7):
        fs, act = by_fy[fy], stm.get((fy, "FY"))
        fs = [f for f in fs if not act or f["disc"] < act["DiscDate"]]      # a forecast stops counting once the year is reported
        t = dict(fy=fy, n=0, up=0, down=0)
        for k in ("sales", "op", "np"):
            v = [f[k] for f in fs if f[k] is not None]
            t[k + "_first"], t[k + "_last"] = (v[0], v[-1]) if v else (None, None)
            t[k + "_act"] = act[{"sales": "Sales", "op": "OP", "np": "NP"}[k]] if act else None
        key = "op" if any(f["op"] is not None for f in fs) else "np"
        v = [f[key] for f in fs if f[key] is not None]
        for x, y in zip(v, v[1:]):
            if y != x:
                t["n"] += 1
                t["up" if y > x else "down"] += 1
        t["basis"] = key
        if fs:
            t["first_disc"] = fs[0]["disc"]
            track.append(t)
    forecast = None
    newest = max(stm.values(), key=lambda r: (r["CurPerEn"] or "", r["DiscDate"]), default=None)
    if newest:                                                   # only a forecast for the year now running (or the next) is current
        fc_now = [f for f in fc if f["fy"] > newest["CurFYEn"] or (f["fy"] == newest["CurFYEn"] and newest["CurPerType"] != "FY")]
    else:
        fc_now = fc
    if fc_now:
        fc = fc_now
        fy = max(f["fy"] for f in fc)
        hist = []
        for f in (f for f in fc if f["fy"] == fy):
            if not hist or any(f[k] != hist[-1][k] for k in ("sales", "op", "np", "eps")):
                hist.append(f)
        cum = max((r for (y, q), r in stm.items() if y == fy), key=lambda r: _QN[r["CurPerType"]], default=None)
        last = hist[-1]
        dps = next((f["dps"] for f in reversed(fc) if f["fy"] == fy and f["dps"] is not None), None)
        past = []                                                # the same quarter in earlier years, against that year's result
        if cum and cum["CurPerType"] != "FY":
            for back in range(1, 6):
                y0 = f"{int(fy[:4]) - back}{fy[4:]}"
                q0, a0 = stm.get((y0, cum["CurPerType"])), stm.get((y0, "FY"))
                if q0 and a0:
                    past.append(dict(fy=y0, sales=_r(q0["Sales"] / a0["Sales"], 4) if q0["Sales"] is not None and a0["Sales"] else None,
                                     op=_r(q0["OP"] / a0["OP"], 4) if q0["OP"] is not None and a0["OP"] and a0["OP"] > 0 else None,
                                     np=_r(q0["NP"] / a0["NP"], 4) if q0["NP"] is not None and a0["NP"] and a0["NP"] > 0 else None))
        forecast = dict(fy=fy, latest=last, history=hist[-12:], dps=dps, past=past,
                        progress=dict(q=cum["CurPerType"], end=cum["CurPerEn"],
                                      sales=_r(cum["Sales"] / last["sales"], 4) if cum["Sales"] is not None and last["sales"] else None,
                                      op=_r(cum["OP"] / last["op"], 4) if cum["OP"] is not None and last["op"] and last["op"] > 0 else None,
                                      np=_r(cum["NP"] / last["np"], 4) if cum["NP"] is not None and last["np"] and last["np"] > 0 else None) if cum else None)
    sh = next((r for r in reversed(rows) if r["ShOutFY"]), None)
    shares = dict(out=sh["ShOutFY"] / adj(sh["DiscDate"]), treasury=(sh["TrShFY"] or 0) / adj(sh["DiscDate"]), asof=sh["DiscDate"]) if sh else None
    earn = sorted({r["DiscDate"] for r in rows if "FinancialStatements" in (r["DocType"] or "")})
    ann = {}
    for r in rows:
        if "FinancialStatements" in (r["DocType"] or "") and r["CurPerType"] in _QN:
            ann[r["DiscDate"]] = dict(disc=r["DiscDate"], time=r["DiscTime"], q=r["CurPerType"], fy=r["CurFYEn"])
    a = annual[-1] if annual else None
    val = dict(eps_f=forecast["latest"]["eps"] if forecast else None, eps_a=a["eps"] if a else None, bps=a["bps"] if a else None,
               dps_f=forecast.get("dps") if forecast else None, dps_a=a["dps"] if a else None, roe=a["roe"] if a else None,
               f_basis="company forecast", a_basis="last fiscal year")
    # what was known when, for the valuation history: each figure takes effect on its disclosure date
    steps = dict(eps_a=[(x["disc"], x["eps"]) for x in annual if x["eps"] is not None],
                 bps=[(x["disc"], x["bps"]) for x in annual if x["bps"] is not None], eps_f=[], dps=[])
    for r in rows:
        stmt = "FinancialStatements" in (r["DocType"] or "")
        nxt = stmt and r["CurPerType"] == "FY"                   # a full-year statement carries the forecast for the next year
        e = r["NxFEPS"] if nxt else r["FEPS"]
        d = r["NxFDivAnn"] if nxt else r["FDivAnn"]
        if d is None and nxt:
            d = r["DivAnn"]                                      # no dividend forecast yet: the dividend just paid
        k = adj(r["DiscDate"])
        if e is not None:
            steps["eps_f"].append((r["DiscDate"], round(e * k, 2)))
        elif stmt:
            steps["eps_f"].append((r["DiscDate"], None))         # a statement without a forecast withdraws the old one
        if d is not None:
            steps["dps"].append((r["DiscDate"], round(d * k, 2)))
    return dict(gaap=gaap, annual=annual[-12:], quarterly=quarterly[-16:], forecast=forecast, shares=shares, earnings_dates=earn,
                last=S.iso(rows[-1]["DiscDate"]) if rows else None, val=val, source="J-Quants archive", track=track[-6:],
                _ann=[ann[k] for k in sorted(ann)], _steps=steps)


def fin_snapshot(fin: dict, close: float | None) -> dict:
    """Today's valuation and the latest fundamentals of one name, as the screener lists them (and as the KPI row shows)."""
    out = V.kpi(close, fin.get("val"))
    ann, fc, sh = fin.get("annual") or [], fin.get("forecast"), fin.get("shares")
    a = ann[-1] if ann else {}
    op_f = fc["latest"].get("op") if fc else None
    out.update(mcap=close * sh["out"] if sh and close else None,
               opm=_r(a["op"] / a["sales"], 4) if a.get("op") is not None and a.get("sales") else None,
               sales_yoy=a.get("sales_yoy"), op_yoy=a.get("op_yoy"), eq_ratio=a.get("eq_ratio"),
               op_fg=_r(op_f / a["op"] - 1, 4) if op_f is not None and a.get("op") and a["op"] > 0 else None)
    return out


# ── annual securities report (EDINET) ────────────────────────────────────────────────────────────────
_OWN = (("NationalAndLocalGovernments", "Government"), ("FinancialInstitutions", "Financial institutions"),
        ("FinancialServiceProviders", "Securities firms"), ("OtherCorporations", "Other corporations"),
        ("ForeignersOtherThanIndividuals", "Foreign institutions"), ("ForeignIndividuals", "Foreign individuals"),
        ("IndividualsAndOthers", "Individuals and others"))


def _seg_name(member: str) -> str:
    m = re.sub(r"^.*?(?:E\d{5}-\d{3})", "", member)
    m = re.sub(r"(ReportableSegments?Member|Member)$", "", m)
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", m).strip() or member


def _annual_report(code: str, sector: str = "") -> dict:
    docs = S.edinet_docs(code)
    if not docs:
        return {}
    by_doc: dict[int, dict] = {d: {} for d, _ in docs}
    for d, e, cx, v in S.edinet_facts([d for d, _ in docs]):
        by_doc[d][(e.split(":", 1)[-1], cx)] = v

    def val(f: dict, names: tuple, ctxs: tuple, contains: bool = False):
        for cx in ctxs:
            for nm in names:
                if not contains:
                    x = S.num(f.get((nm, cx)))
                    if x is not None:
                        return x
                else:
                    for (e, c), v in f.items():
                        if c == cx and nm in e and S.num(v) is not None:
                            return S.num(v)
        return None

    years = []
    for d, end in docs:
        f = by_doc[d]
        years.append(dict(
            fy=end,
            employees=val(f, ("NumberOfEmployees",), ("CurrentYearInstant", "CurrentYearInstant_NonConsolidatedMember"))
            or val(f, ("NumberOfEmployees",), ("CurrentYearDuration", "CurrentYearInstant"), contains=True),
            salary=val(f, ("AverageAnnualSalaryInformationAboutReportingCompanyInformationAboutEmployees",), ("CurrentYearInstant_NonConsolidatedMember", "CurrentYearInstant")),
            age=val(f, ("AverageAgeYearsInformationAboutReportingCompanyInformationAboutEmployees",), ("CurrentYearInstant_NonConsolidatedMember", "CurrentYearInstant")),
            tenure=val(f, ("AverageLengthOfServiceYearsInformationAboutReportingCompanyInformationAboutEmployees",), ("CurrentYearInstant_NonConsolidatedMember", "CurrentYearInstant")),
            rd=val(f, ("ResearchAndDevelopmentExpensesResearchAndDevelopmentActivities", "ResearchAndDevelopmentExpensesSGA"), ("CurrentYearDuration", "CurrentYearDuration_NonConsolidatedMember")),
            capex=val(f, ("CapitalExpendituresOverviewOfCapitalExpendituresEtc",), ("CurrentYearDuration", "CurrentYearDuration_NonConsolidatedMember")),
            dep=val(f, ("DepreciationAndAmortizationOpeCF",), ("CurrentYearDuration", "CurrentYearDuration_NonConsolidatedMember"), contains=True),
            holders=val(f, ("NumberOfShareholdersTotal",), ("CurrentYearInstant_OrdinaryShareMember", "CurrentYearInstant")),
            own={label: val(f, ("PercentageOfShareholdings" + k,), ("CurrentYearInstant_OrdinaryShareMember", "CurrentYearInstant")) for k, label in _OWN}))
    f = by_doc[docs[-1][0]]
    seg: dict[str, dict] = {}
    for (e, cx), v in f.items():
        m = re.match(r"(CurrentYear|Prior1Year)(Duration|Instant)_(.+)$", cx)
        if not m or "NonConsolidated" in cx or "_" in m.group(3).replace("jpcrp030000-asr_", ""):
            continue
        member = m.group(3)
        if not re.search(r"ReportableSegments?Member$", member) or member == "ReportableSegmentsMember":      # the latter is the total
            continue
        x = S.num(v)
        if x is None:
            continue
        s = seg.setdefault(member, dict(name=_seg_name(member)))
        cur = m.group(1) == "CurrentYear"
        if "ExternalCustomers" in e:
            s["sales" if cur else "sales_prev"] = x
        elif re.search(r"SegmentProfit|SegmentIncome|OperatingProfitLoss|OperatingIncome", e) and "Adjust" not in e and cur:
            s.setdefault("profit", x)
        elif e == "NumberOfEmployees" and cur:
            s["employees"] = x
    segs = sorted((s for s in seg.values() if len(s) > 1), key=lambda s: -(s.get("sales") or 0))
    return dict(years=years, segments=segs, last=docs[-1][1], stm=FD.statements(docs, by_doc, sector in FD.FINANCIAL),
                seg_hist=FD.segments(docs, by_doc))


# ── assembly ─────────────────────────────────────────────────────────────────────────────────────────
def _ret(c: list, i: int, back: int):
    j = i - back
    while j >= 0 and c[j] is None:
        j -= 1
    return c[i] / c[j] - 1 if j >= 0 and c[i] and c[j] else None


CLOSE_MOVED = "2024-11-05"                                     # the TSE close moved from 15:00 to 15:30 on this day


def _reactions(ann: list[dict], cal: list[str], c: list, tpx: dict) -> list[dict]:
    """Price move after each earnings announcement: from the last close before the news to the next close, and to
    the close five sessions on, each less the TOPIX move. News at or after the close counts from that day's close."""
    out = []
    n = len(cal)
    for a in ann[-16:]:
        i = bisect.bisect_left(cal, a["disc"])
        if i >= n:
            continue
        after = cal[i] == a["disc"] and (not a["time"] or a["time"] >= ("15:30" if a["disc"] >= CLOSE_MOVED else "15:00"))
        base = i if after else i - 1
        j = base + 1
        if base < 0 or j >= n or not c[base] or not c[j]:
            continue

        def rel(k):
            if k >= n or not c[k]:
                return None, None
            t0, t1 = tpx.get(cal[base]), tpx.get(cal[k])
            r = c[k] / c[base] - 1
            return round(r, 4), round(r - (t1 / t0 - 1), 4) if t0 and t1 else None

        r1, x1 = rel(j)
        r5, x5 = rel(j + 4)
        out.append(dict(disc=a["disc"], time=a["time"], q=a["q"], fy=a["fy"], day=cal[j], after=after, r1=r1, x1=x1, r5=r5, x5=x5))
    return out


def detail(code: str) -> dict:
    code = code.strip().upper()
    key = store.version()
    with _lock:
        hit = _cache.get(code)
    if hit and hit[0] == key:
        return hit[1]
    out = _build(code)
    with _lock:
        if len(_cache) > 40:
            _cache.pop(next(iter(_cache)))
        _cache[code] = (key, out)
    return out


def detail_gz(code: str) -> tuple[int, bytes]:
    """(store version, gzipped JSON) of detail(), kept compressed: a second visit needs no JSON or gzip work."""
    code = code.strip().upper()
    ver = store.version()
    key = (code, ver)
    with _lock:
        hit = _gz.get(code)
        if hit and hit[0] == ver:
            _gz.move_to_end(code)
            return hit
        fut = _building.get(key)
        mine = fut is None
        if mine:
            fut = _building[key] = Future()
    if not mine:
        return fut.result()
    try:
        body = json.dumps(_build(code), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        res = (ver, gzip.compress(body, 1))
        with _lock:
            _gz[code] = res
            _gz.move_to_end(code)
            while len(_gz) > GZ_MAX:
                _gz.popitem(last=False)
        fut.set_result(res)
        return res
    except BaseException as e:
        fut.set_exception(e)
        raise
    finally:
        with _lock:
            _building.pop(key, None)


def _build(code: str) -> dict:
    meta = _meta(code)
    jq = S.jq_available()
    f_margin, f_jsf, f_share, f_rows = (_io.submit(f, code) for f in (_margin, _jsf, _short_share, _short_rows))
    f_ar, f_disc = _io.submit(_annual_report, code, (meta or {}).get("sector", "")), _io.submit(S.disclosures, code)
    px = S.prices(code) if jq else B.prices(code)
    if not px["d"]:
        raise ValueError(f"No price history for {code}")
    adj = _Adj(px["d"], px["cf"])
    margin, (bal, fee), share = f_margin.result(), f_jsf.result(), f_share.result()
    last_px = px["d"][-1]
    extra = sorted({d for src in (margin, bal, fee) for d in src if d > last_px}
                   | {r[0] for r in store.q("SELECT DISTINCT calc_date FROM short_pos WHERE code=? AND calc_date>?", (code, last_px))})
    cal = px["d"] + extra
    n, n_px = len(cal), len(px["d"])
    idx = {d: i for i, d in enumerate(cal)}
    pad = [None] * len(extra)

    def series(src: dict, col: int, shares: bool = False) -> list:
        arr = [None] * n
        for d, t in src.items():
            i = idx.get(d)
            if i is not None and t[col] is not None:
                arr[i] = round(t[col] / adj(d)) if shares else t[col]
        return arr

    tpx = _tpx()
    sshare = [None] * n
    for d, v in share.items():
        if d in idx:
            sshare[idx[d]] = round(v, 4)
    sshare20, win = [None] * n, []
    for i in range(n):
        if sshare[i] is not None:
            win.append(sshare[i])
            win = win[-20:]
            if len(win) >= 10:
                sshare20[i] = round(sum(win) / len(win), 4)

    short = _short(f_rows.result(), cal, adj)
    c = px["c"]
    li = max((i for i in range(n_px) if c[i] is not None), default=None)
    if li is None:
        raise ValueError(f"No traded price for {code}")
    close = c[li]
    fin = _financials(code, adj) if jq else B.fin(code, close, cal[li])
    steps = fin.pop("_steps", {})
    fin["reactions"] = _reactions(fin.pop("_ann", []), px["d"], c, _tpx())
    snap = fin_snapshot(fin, close)
    bench = [tpx.get(d) for d in cal[:n_px]]
    pi = max((i for i in range(li) if c[i] is not None), default=None)
    va20 = [x for x in px["va"][max(0, li - 19):li + 1] if x]
    v20 = [x for x in px["v"][max(0, li - 19):li + 1] if x]
    yr = [x for x in c[max(0, li - 251):li + 1] if x is not None]
    sh = fin.get("shares") if fin else None
    m_last = max(margin) if margin else None
    ml = margin[m_last] if m_last else None
    ml_adj = [round(x / adj(m_last)) if x is not None else None for x in ml] if ml else None
    b_last = max(bal) if bal else None
    f_last = max(fee) if fee else None
    t_i = max((i for i in range(n) if short["total"][i] is not None), default=None)
    ytd0 = max((i for i in range(li + 1) if cal[i] < cal[li][:4] + "-01-01" and c[i] is not None), default=None)

    def rel(back):
        r = _ret(c, li, back)
        j = li - back
        t0, t1 = tpx.get(cal[max(j, 0)]), tpx.get(cal[li])
        return dict(stock=_r(r), topix=_r(t1 / t0 - 1) if t0 and t1 and j >= 0 else None)

    kpi = dict(
        date=cal[li], close=close, chg=_r(close / c[pi] - 1) if pi is not None and c[pi] else None,
        mcap=close * sh["out"] if sh else None, shares=sh, adv=sum(va20) / len(va20) if va20 else None,
        hi52=max(yr) if yr else None, lo52=min(yr) if yr else None,
        ret={"1M": rel(21), "3M": rel(63), "6M": rel(126), "1Y": rel(252),
             "YTD": dict(stock=_r(close / c[ytd0] - 1) if ytd0 is not None else None,
                         topix=_r(tpx[cal[li]] / tpx[cal[ytd0]] - 1) if ytd0 is not None and tpx.get(cal[li]) and tpx.get(cal[ytd0]) else None)},
        per=snap["per"], per_basis=snap["per_basis"], pbr=snap["pbr"], dy=snap["dy"], dy_basis=snap["dy_basis"], roe=snap["roe"],
        opm=snap["opm"], sales_yoy=snap["sales_yoy"], op_yoy=snap["op_yoy"], tech=T.snapshot(c[:li + 1], bench[:li + 1]),
        short_total=short["total"][t_i] if t_i is not None else None, short_n=short["n"][t_i] if t_i is not None else None,
        margin=dict(date=m_last, short=ml_adj[0], long=ml_adj[1], ratio=_r(ml_adj[1] / ml_adj[0], 2) if ml_adj[0] else None,
                    long_pct=_r(ml_adj[1] / sh["out"], 4) if sh and ml_adj[1] is not None else None,
                    short_pct=_r(ml_adj[0] / sh["out"], 4) if sh and ml_adj[0] is not None else None,
                    long_days=_r(ml_adj[1] / (sum(v20) / len(v20)), 1) if v20 and ml_adj[1] is not None else None) if ml_adj else None,
        jsf=dict(date=b_last, loan=_r(bal[b_last][0] / adj(b_last), 0) if bal[b_last][0] is not None else None,
                 stock=_r(bal[b_last][1] / adj(b_last), 0) if bal[b_last][1] is not None else None) if b_last else None,
        fee=dict(date=f_last, rate=fee[f_last][0], days=fee[f_last][1], excess=fee[f_last][2], max_rate=fee[f_last][3]) if f_last else None)

    return dict(
        code=code, meta=meta or dict(code=code, name=code, name_jp="", sector="", size="", market="", margin=""),
        cal=cal, px=dict(o=px["o"] + pad, h=px["h"] + pad, l=px["l"] + pad, c=c + pad, v=px["v"] + pad, va=px["va"] + pad, src=px["src"], last=last_px),
        topix=[tpx.get(d) for d in cal], kpi=kpi,
        sd=dict(short_total=short["total"], short_n=short["n"], short_lines=short["lines"], holders=short["holders"], reports=short["reports"],
                short_first=short.get("first"), n_reports=short.get("n_reports", 0),
                m_short=series(margin, 0, True), m_long=series(margin, 1, True), m_short_neg=series(margin, 2, True), m_short_std=series(margin, 3, True),
                m_long_neg=series(margin, 4, True), m_long_std=series(margin, 5, True),
                jsf_loan=series(bal, 0, True), jsf_stock=series(bal, 1, True), fee=series(fee, 0), fee_excess=series(fee, 2, True),
                sshare=sshare, sshare20=sshare20, flags=_flags(code),
                last=dict(short=max((r["disc"] for r in short["reports"]), default=None), margin=m_last, jsf=b_last, fee=f_last,
                          sshare=max(share) if share else None)),
        tech={k: v + pad for k, v in T.series(c, bench).items()}, val=V.series(cal, n_px, c, steps), val_basis=fin.get("val"),
        fin=fin, ar=f_ar.result(), disc=f_disc.result())


# ── start page ───────────────────────────────────────────────────────────────────────────────────────
def screens() -> dict:
    """Lists for the start page, from the latest collected day (falls back to the archive for short positions)."""
    universe()
    nm = lambda c: (_uni.get(c) or {}).get("name", "")
    out = {}
    d = store.q("SELECT max(disc_date) FROM short_pos")[0][0]
    if d:
        rows = [dict(code=r[0], seller=r[1], ratio=r[2], prev=r[3], calc=r[4]) for r in
                store.q("SELECT code, seller, ratio, prev_ratio, calc_date FROM short_pos WHERE disc_date=?", (d,))]
    elif S.jq_available():
        d = S.iso(S.jq("select max(DiscDate) from eq_short_sale_report")[0][0])
        rows = [dict(code=str(r[0])[:4], seller=r[1], ratio=S.num(r[2]), prev=S.num(r[3]), calc=S.iso(r[4])) for r in
                S.jq("select Code, SSName, ShrtPosToSO, PrevRptRatio, CalcDate from eq_short_sale_report where DiscDate = ?", [d])]
    else:
        rows = []
    for r in rows:
        r["name"] = nm(r["code"])
        r["chg"] = round(r["ratio"] - r["prev"], 5) if r["ratio"] is not None and r["prev"] is not None else None
    rows = [r for r in rows if r["chg"] is not None and r["name"]]
    out["short"] = dict(date=d, up=sorted(rows, key=lambda r: -r["chg"])[:15], down=sorted(rows, key=lambda r: r["chg"])[:15])
    d = store.q("SELECT max(date) FROM jsf_fee")[0][0]
    out["fee"] = dict(date=d, rows=[dict(code=r[0], name=nm(r[0]), rate=r[1], days=r[2], excess=r[3], max_rate=r[4]) for r in
                                    store.q("SELECT code, rate, days, excess, max_rate FROM jsf_fee WHERE date=? AND rate>0 ORDER BY rate/max_rate DESC, rate DESC LIMIT 20", (d,))] if d else [])
    lists = {}
    for kind in ("daily_pub", "margin_reg"):
        snap = store.q("SELECT max(snap_date) FROM flag WHERE kind=?", (kind,))[0][0]
        lists[kind] = dict(date=snap, rows=[dict(code=r[0], name=nm(r[0]), since=r[1], detail=r[2]) for r in
                                            store.q("SELECT code, since, detail FROM flag WHERE kind=? AND snap_date=? ORDER BY since DESC", (kind, snap))] if snap else [])
    out["lists"] = lists
    return out


def status() -> dict:
    """Last date held per dataset, for the footer and the Data page. Kept for STATUS_SEC seconds, or until new data is collected."""
    global _status
    ver, now = store.version(), time.monotonic()
    if _status and _status[0] == ver and now - _status[1] < STATUS_SEC:
        return _status[2]
    out = _read_status()
    _status = (ver, now, out)
    return out


def _read_status() -> dict:
    col = store.last_dates()
    arc = {}
    if S.jq_available():
        for name, sql in (("prices", "select max(Date) from eq_prices_daily"), ("short positions", "select max(DiscDate) from eq_short_sale_report"),
                          ("margin balances", "select max(Date) from eq_margin_interest"), ("short-sale share", "select max(Date) from eq_breakdown"),
                          ("earnings summaries", "select max(DiscDate) from fin_summary"), ("JSF balances", "select max(AppDate) from jsf_zandaka")):
            arc[name] = S.iso(S.jq(sql)[0][0])
    return dict(mode="archive" if S.jq_available() else "bbg", archive=arc, collected=col, edinet=S.edinet_last(), tdnet=S.tdnet_last(),
                bbg=S.bbg_last(), bbg_error=B.error(), paths=dict(archive=S.config.JQ_DB, store=S.config.STORE, bbg=S.config.DB_MODULE))
