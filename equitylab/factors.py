"""Factors within a universe: scores, the return of the best fifth less the worst fifth, and the rows the page
crosses and combines.

  table(uni="t500") → dict(asof, universe, n, factors=[{key, name, parts, n, ls={d1, w1, m1, m3}, q={lag: [5 means]}}],
                           path={dates, <factor>: [...]}, keys, rows,
                           hist={lag: {start, rows=[[return since, score of each factor then], …]}})   # same order as rows

A factor is the mean of the percentile ranks of its parts within the universe (1 = best), ranked again. A higher score
is what the factor's name says: cheaper, growing faster, stronger price, more profitable, estimates rising, calmer,
smaller.

Returns are measured honestly forward: for the return over the last L sessions the scores are those of L sessions ago.
Price-based parts (momentum, volatility) are recomputed at that day and estimate revisions use the consensus of that
day. Valuation takes the latest reported figures at that day's price, and profitability and growth the latest figures:
exact for a day or a week, an approximation over months when results came out in between. Portfolios are
equal-weighted. `path` follows the fifths formed 63 sessions ago, day by day.
"""
from __future__ import annotations

import math
import os
import threading

from . import day as D
from . import screen
FACTORS = [
    ("value", "Value", [("ey", 1, "earnings yield (consensus EPS)"), ("by", 1, "book yield"), ("dy", 1, "dividend yield")]),
    ("growth", "Growth", [("sales_yoy", 1, "sales growth"), ("eps_fg", 1, "consensus EPS over trailing EPS")]),
    ("momentum", "Momentum", [("mom", 1, "12-month return, the last month left out")]),
    ("quality", "Quality", [("roe", 1, "ROE"), ("opm", 1, "operating margin")]),
    ("revision", "Revisions", [("rev1m", 1, "consensus EPS, 4-week change"), ("rev3m", 1, "consensus EPS, 13-week change")]),
    ("lowrisk", "Low risk", [("vol60", -1, "60-day volatility"), ("beta", -1, "beta")]),
    ("size", "Small size", [("mcap", -1, "market capitalisation")]),
]
# where each part comes from: dataset.column of BloombergDB, and how it is turned into the figure ranked
SOURCE = {
    "ey": "estimates.best_eps (1BF) ÷ prices_daily.close; trailing EPS (fundamentals.ttm_eps) where there is no consensus",
    "by": "fundamentals.bvps ÷ prices_daily.close", "dy": "ref_facts.EQY_DVD_YLD_IND (indicated annual dividend ÷ price)",
    "sales_yoy": "fundamentals.sales, the last four quarters against the four before", "eps_fg": "estimates.best_eps (1BF) against fundamentals.ttm_eps, symmetric change",
    "mom": "prices_daily.close (adjusted): the close 21 sessions ago ÷ the close 252 sessions ago − 1", "roe": "fundamentals.roe, latest quarter",
    "opm": "fundamentals.oper_margin and sales: operating profit ÷ sales, last fiscal year",
    "rev1m": "estimates.best_eps (1BF): now against 4 weekly rows ago, symmetric change", "rev3m": "estimates.best_eps (1BF): now against 13 weekly rows ago, symmetric change",
    "vol60": "prices_daily.close: standard deviation of 60 daily returns × √252", "beta": "prices_daily.close against TPX Index (series_daily), 250 sessions",
    "mcap": "ref_facts.CUR_MKT_CAP",
}
LAGS = (("d1", 1), ("w1", 5), ("m1", 21), ("m3", 63))
_state: dict = dict(key=None, out={})
_lock = threading.Lock()


def _r(x, n=4):
    return round(x, n) if x is not None else None


def _ranks(vals: dict[str, float]) -> dict[str, float]:
    """code → percentile rank in (0, 1], ties averaged."""
    xs = sorted(vals.items(), key=lambda kv: kv[1])
    n, out, i = len(xs), {}, 0
    while i < n:
        j = i
        while j + 1 < n and xs[j + 1][1] == xs[i][1]:
            j += 1
        for k in range(i, j + 1):
            out[xs[k][0]] = ((i + j) / 2 + 1) / n
        i = j + 1
    return out


def _est_at(est: tuple | None, day: str, weeks: int):
    """Symmetric change of the consensus EPS over `weeks` weekly rows, as known on `day`."""
    if not est:
        return None
    dates, eps = est
    i = len(dates) - 1
    while i >= 0 and dates[i] > day:
        i -= 1
    if i - weeks < 0 or eps[i] is None or eps[i - weeks] is None:
        return None
    a, b = eps[i], eps[i - weeks]
    return (a - b) / ((abs(a) + abs(b)) / 2) if abs(a) + abs(b) else None


def _inputs(codes: list[str], rows: dict, p: dict, est: dict, i: int) -> dict[str, dict]:
    """The factor parts of every code as of panel day i."""
    dates, last = p["dates"], len(p["dates"]) - 1
    out = {}
    for code in codes:
        c, r = p["c"].get(code), rows[code]
        if not c or c[i] is None or c[last] is None:
            continue
        k = c[i] / c[last]                                       # that day's price over today's
        x = dict(ey=1 / (r["per"] * k) if r.get("per") and r["per"] > 0 else None, by=1 / (r["pbr"] * k) if r.get("pbr") and r["pbr"] > 0 else None,
                 dy=r["dy"] / k if r.get("dy") is not None else None, sales_yoy=r.get("sales_yoy"), eps_fg=r.get("eps_fg"), roe=r.get("roe"), opm=r.get("opm"),
                 beta=r.get("beta"), mcap=r["mcap"] * k if r.get("mcap") else None)
        a, b = (c[i - 21] if i >= 21 else None), (c[i - 252] if i >= 252 else None)
        x["mom"] = a / b - 1 if a and b else None
        if x["mom"] is None and i == last and r.get("r1y") is not None and r.get("r1m") is not None:
            x["mom"] = (1 + r["r1y"]) / (1 + r["r1m"]) - 1
        if i == last:
            x["vol60"], x["rev1m"], x["rev3m"] = r.get("vol60"), r.get("rev1m"), r.get("rev3m")
        else:
            w = [c[j] / c[j - 1] - 1 for j in range(max(1, i - 59), i + 1) if c[j] is not None and c[j - 1]]
            if len(w) >= 40:
                mu = sum(w) / len(w)
                x["vol60"] = math.sqrt(sum((v - mu) ** 2 for v in w) / (len(w) - 1) * 252)
            else:
                x["vol60"] = None
            x["rev1m"], x["rev3m"] = _est_at(est.get(code), dates[i], 4), _est_at(est.get(code), dates[i], 13)
        out[code] = x
    return out


def _scores(inp: dict[str, dict]) -> dict[str, dict[str, float]]:
    """factor → code → score in (0, 1]."""
    out = {}
    for key, _, parts in FACTORS:
        acc: dict[str, list] = {}
        for part, sign, _ in parts:
            for code, rk in _ranks({code: x[part] * sign for code, x in inp.items() if x.get(part) is not None}).items():
                acc.setdefault(code, []).append(rk)
        out[key] = _ranks({code: sum(v) / len(v) for code, v in acc.items()})
    return out


def _fifths(score: dict[str, float]) -> list[list[str]]:
    q: list[list[str]] = [[], [], [], [], []]
    for code, s in score.items():
        q[min(4, int(math.ceil(s * 5)) - 1)].append(code)
    return q


def _build(uni: str) -> dict:
    t, p = screen.table(), D._panel()
    k = {name: i for i, name in enumerate(t["keys"])}
    rows = {r[k["code"]]: {name: r[i] for name, i in k.items()} for r in t["rows"]}
    u = p["uni"]
    codes = [c for c in rows if c in u and u[c].get("sector") not in ("Not in TSE-33", "", None) and D.in_uni(u[c], uni)
             and (uni in ("t100", "t500") or (rows[c].get("adv") or 0) >= D.LIQ)]
    dates, last, est = p["dates"], len(p["dates"]) - 1, t.get("est") or {}
    now = _scores(_inputs(codes, rows, p, est, last))
    fac = {key: dict(key=key, name=name, parts=[d for _, _, d in parts], defs=[dict(text=d, sign=sg, source=SOURCE.get(p, "")) for p, sg, d in parts], n=len(now[key]), ls={}, q={}) for key, name, parts in FACTORS}
    path, hist = None, {}
    for lab, lag in LAGS:
        i = last - lag
        if i < 60:
            continue
        sc = _scores(_inputs(codes, rows, p, est, i))
        fwd = {c: p["c"][c][last] / p["c"][c][i] - 1 for c in codes if p["c"].get(c) and p["c"][c][i] and p["c"][c][last]}
        hist[lab] = dict(start=dates[i], rows=[[_r(fwd.get(c), 5)] + [_r(sc[f[0]].get(c), 3) for f in FACTORS] for c in codes])
        for key in fac:
            q = _fifths(sc[key])
            means = []
            for grp in q:
                rr = [p["c"][c][last] / p["c"][c][i] - 1 for c in grp if p["c"][c][i] and p["c"][c][last]]
                means.append(sum(rr) / len(rr) if rr else None)
            fac[key]["q"][lab] = [_r(m, 5) for m in means]
            fac[key]["ls"][lab] = _r(means[4] - means[0], 5) if means[4] is not None and means[0] is not None else None
            if lab == "m3":                                      # the same fifths, followed day by day
                path = path or dict(dates=dates[i:])

                def lvl(grp, j, i=i):
                    rr = [p["c"][c][j] / p["c"][c][i] for c in grp if p["c"][c][i] and p["c"][c][j]]
                    return sum(rr) / len(rr) if rr else None
                path[key] = [_r((lvl(q[4], j) or 1) - (lvl(q[0], j) or 1), 5) for j in range(i, last + 1)]
    keys = ["code", "name", "name_jp", "sector", "mcap", "close", "chg", "r1w", "r1m", "r3m", "per", "pbr", "dy", "roe", "rev3m", "tp_up"] + [f[0] for f in FACTORS]
    out_rows = []
    for c in codes:
        r = rows[c]
        out_rows.append([c, u[c]["name"], u[c].get("name_jp") or "", u[c]["sector"]] + [r.get(x) for x in keys[4:16]] + [_r(now[f[0]].get(c), 3) for f in FACTORS])
    out = dict(asof=t["asof"], source=t["source"], universe=D.UNIS[uni], n=len(codes), factors=list(fac.values()), path=path, keys=keys, rows=out_rows, hist=hist)
    _snapshot(uni, out)
    return out


def _snapshot(uni: str, out: dict) -> None:
    """Keep the day's scores (data\\factors.db): the scores of a past day cannot be rebuilt exactly later, because results and
    estimates are held as they stand now. One row a company, a universe and a day; a day already kept is replaced."""
    import sqlite3
    from . import config
    try:
        k = out["keys"].index(FACTORS[0][0])
        with sqlite3.connect(os.path.join(config.DATA, "factors.db")) as c:
            cols = ", ".join(f[0] for f in FACTORS)
            c.execute(f"create table if not exists scores (asof text, uni text, code text, {', '.join(f[0] + ' real' for f in FACTORS)}, primary key (asof, uni, code))")
            c.execute("delete from scores where asof = ? and uni = ?", (out["asof"], uni))
            c.executemany(f"insert into scores (asof, uni, code, {cols}) values ({', '.join('?' * (3 + len(FACTORS)))})",
                          [[out["asof"], uni, r[0]] + r[k:k + len(FACTORS)] for r in out["rows"]])
    except Exception as e:  # noqa: BLE001  the page does not depend on the copy
        print(f"  factor scores not kept: {type(e).__name__}: {e}", flush=True)


def kept() -> list[dict]:
    """Days of scores kept, by universe."""
    import sqlite3
    from . import config
    p = os.path.join(config.DATA, "factors.db")
    if not os.path.isfile(p):
        return []
    with sqlite3.connect(p) as c:
        return [dict(uni=r[0], days=r[1], first=r[2], last=r[3], rows=r[4]) for r in c.execute("select uni, count(distinct asof), min(asof), max(asof), count(*) from scores group by 1 order by 1")]


def table(uni: str = "t500") -> dict:
    if uni not in D.UNIS:
        raise ValueError("unknown universe")
    key = screen.table()["built"]
    with _lock:
        if _state["key"] != key:
            _state.update(key=key, out={})
        hit = _state["out"].get(uni)
    if hit is None:
        hit = _build(uni)
        with _lock:
            _state["out"][uni] = hit
    return hit
