"""Screener table: one row per listing with price, valuation, fundamental and supply-and-demand measures.

Every measure uses the same function as the stock page (tech.snapshot, stock.fin_snapshot, the short-position
rule), so a row agrees with the page of that stock. The table is built once per data state (about ten seconds),
kept in memory and in data\\cache\\screen.pkl, and rebuilt when a last date changes.

  table()  → dict(asof, source, keys, rows, built, seconds)        rows[i] is a list in the order of keys
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import pickle
import threading
import time

from . import bbg as B
from . import config
from . import sources as S
from . import stock
from . import collected as store
from . import tech as T
VERSION = 6
WIN = 320                              # trading days read: 252 for one-year figures plus room for the averages
KEYS = ["code", "size", "close", "chg", "mcap", "adv", "va", "r1w", "r1m", "r3m", "r6m", "r1y", "ytd", "vol60", "hi52", "ma25", "ma200", "rsi", "beta",
        "per", "pbr", "dy", "roe", "opm", "sales_yoy", "op_yoy", "op_fg", "eq_ratio", "short", "mlr", "mdays",
        "eps_fg", "rev1m", "rev3m", "tp_up", "rating", "rating_chg", "n_est", "surp", "last_earn", "next_earn", "next_est"]      # consensus: BloombergDB only
_state: dict = dict(key=None, table=None, gz=None, checked=0.0)
_lock = threading.Lock()


def _r(x, n=4):
    return round(x, n) if x is not None else None


# ── inputs ───────────────────────────────────────────────────────────────────────────────────────────
def _panel_archive() -> dict:
    """Last WIN days of every listing, split-adjusted to the last day: dict(dates, c, v, va) with code → list."""
    days = [r[0] for r in S.jq(f"select Date from eq_prices_daily group by Date order by Date desc limit {int(WIN)}")][::-1]
    idx, n = {d: i for i, d in enumerate(days)}, len(days)
    raw: dict[str, list] = {}
    for code, d, c, vo, va, f in S.jq("select Code, Date, C, Vo, Va, AdjFactor from eq_prices_daily where Date >= ?", [days[0]]):
        if len(code) != 5 or code[4] != "0":
            continue
        x = raw.get(code)
        if x is None:
            x = raw[code] = [[None] * n, [None] * n, [None] * n, [None] * n]
        i = idx[d]
        x[0][i], x[1][i], x[2][i], x[3][i] = c, vo, va, f
    cs, vs, vas = {}, {}, {}
    for code, (c, v, va, f) in raw.items():
        k = 1.0
        for i in range(n - 1, -1, -1):                         # factor of a day = product of the adjustment factors after it
            a = f[i]
            if k != 1.0:
                if c[i] is not None:
                    c[i] = round(c[i] * k, 4)
                if v[i] is not None:
                    v[i] = v[i] / k
            if a and a > 0 and a != 1.0:
                k *= a
        cs[code[:4]], vs[code[:4]], vas[code[:4]] = c, v, va
    return dict(dates=[S.iso(d) for d in days], c=cs, v=vs, va=vas)


def _adj_archive(cut: str) -> dict:
    """code → split factor by date (stock._Adj), from the adjustment factors since cut."""
    ev: dict[str, list] = {}
    for code, d, f in S.jq("select Code, Date, AdjFactor from eq_prices_daily where AdjFactor is not null and AdjFactor <> 1 and AdjFactor > 0 and Date >= ? order by Code, Date", [cut]):
        ev.setdefault(code[:4], []).append((S.iso(d), f))
    out = {}
    for code, e in ev.items():
        cf, k = [1.0] * (len(e) + 1), 1.0
        for i in range(len(e) - 1, -1, -1):                    # a figure dated on a split day is already on the new basis
            k *= e[i][1]
            cf[i] = k
        out[code] = stock._Adj(["0000-00-00"] + [d for d, _ in e], cf)
    return out


def _fin_archive(cut: str, adj: dict, one) -> dict:
    """code → financials block, from the earnings summaries disclosed since cut."""
    rows = S.jq_dicts(f"select Code, {', '.join(stock._FIN)} from fin_summary where DiscDate >= ? order by Code, DiscDate, DiscTime", [cut])
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r.pop("Code")[:4], []).append(r)
    return {code: stock._fin_build(rs, adj.get(code, one)) for code, rs in by.items()}


def _shorts(ref_day: str) -> dict:
    """code → reported short positions of 0.5% or more, summed over each holder's latest report (the rule of stock._short)."""
    since = (dt.date.fromisoformat(ref_day) - dt.timedelta(days=stock.STALE_DAYS)).isoformat()
    latest: dict = {}                                           # (code, holder) → (calc date, source rank, disclosed, ratio)
    if S.jq_available():
        for code, calc, disc, seller, fund, ratio in S.jq("""select Code, CalcDate, DiscDate, SSName, FundName, ShrtPosToSO
                                                              from eq_short_sale_report where CalcDate >= ?""", [since]):
            fund = "" if (fund or "").strip() in ("-", "N/A", "") else fund.strip()
            k, v = (str(code)[:4], stock._hkey((seller or "").strip(), fund)), (S.iso(calc), 0, S.iso(disc) or "", S.num(ratio))
            if v[3] is not None and (k not in latest or v[:3] > latest[k][:3]):
                latest[k] = v
    for code, calc, disc, seller, fund, ratio in store.q("SELECT code, calc_date, disc_date, seller, fund, ratio FROM short_pos WHERE calc_date >= ?", (since,)):
        k, v = (code, stock._hkey(seller, fund or "")), (calc, 1, disc or "", ratio)
        if ratio is not None and (k not in latest or (v[0], v[1]) >= (latest[k][0], latest[k][1])):
            latest[k] = v
    out: dict[str, float] = {}
    for (code, _), v in latest.items():
        if round(v[3], 5) >= 0.005:
            out[code] = out.get(code, 0.0) + round(v[3], 5)
    return out


def _margin(ref_day: str) -> dict:
    """code → (date, short, long) of the latest margin balance in the last 40 days, shares as published."""
    since = (dt.date.fromisoformat(ref_day) - dt.timedelta(days=40)).isoformat()
    out: dict[str, tuple] = {}
    if S.jq_available():
        for code, d, sh, lg in S.jq("select Code, Date, ShrtVol, LongVol from eq_margin_interest where Date >= ? order by Date", [since]):
            out[str(code)[:4]] = (S.iso(d), S.num(sh), S.num(lg))
    for code, d, sh, lg in store.q("SELECT code, date, short, long FROM margin WHERE date >= ? ORDER BY date", (since,)):
        if code not in out or d >= out[code][0]:
            out[code] = (d, sh, lg)
    return out


# ── build ────────────────────────────────────────────────────────────────────────────────────────────
def _price_row(c: list, v: list | None, va: list, dates: list[str], bench: list) -> dict | None:
    li = max((i for i in range(len(c)) if c[i] is not None), default=None)
    if li is None or li < len(c) - 10:                         # nothing traded in the last ten days: not listed any more
        return None
    a = T.ffill(c)
    close = c[li]

    def ret(back):
        j = li - back
        return _r(close / a[j] - 1) if j >= 0 and a[j] else None

    y0 = max((i for i in range(li + 1) if dates[i] < dates[li][:4] + "-01-01" and c[i] is not None), default=None)
    va20 = [x for x in va[max(0, li - 19):li + 1] if x]
    v20 = [x for x in v[max(0, li - 19):li + 1] if x] if v else [x / a[i] for i, x in enumerate(va[:li + 1]) if x and a[i] and i > li - 20]
    t = T.snapshot(c[:li + 1], bench[:li + 1], full=False)
    return dict(close=close, date=dates[li], chg=ret(1), adv=sum(va20) / len(va20) if va20 else None, vol20=sum(v20) / len(v20) if v20 else None,
                va=va[li] if li == len(c) - 1 else None, r1w=ret(5), r1m=ret(21), r3m=ret(63), r6m=ret(126), r1y=ret(252), ytd=_r(close / c[y0] - 1) if y0 is not None else None,
                vol60=_r(t.get("vol60")), hi52=_r(t.get("hi52_dev")), ma25=_r(t.get("ma25_dev")), ma200=_r(t.get("ma200_dev")),
                rsi=_r(t.get("rsi"), 1), beta=_r(t.get("beta"), 2))


def _breadth(dates: list[str], closes: list[list], vas: list[list]) -> dict:
    """Market breadth by day over the panel: advancers and decliners, turnover, the share of listings above their
    25- and 75-day averages, and new 252-day highs and lows (from the 253rd day of the panel on)."""
    n = len(dates)
    up, dn, flat, va, a25, n25, a75, n75, hi, lo = ([0] * n for _ in range(10))
    for c, v in zip(closes, vas):
        f = T.ffill(c)
        s25 = s75 = 0.0
        for i in range(n):
            x = f[i]
            if v[i]:
                va[i] += v[i]
            if x is None:
                continue
            s25 += x
            s75 += x
            if i >= 25 and f[i - 25] is not None:
                s25 -= f[i - 25]
            if i >= 75 and f[i - 75] is not None:
                s75 -= f[i - 75]
            if c[i] is None:
                continue                                         # not traded: counts in no column of the day
            p = f[i - 1] if i else None
            if p is not None:
                if x > p:
                    up[i] += 1
                elif x < p:
                    dn[i] += 1
                else:
                    flat[i] += 1
            if i >= 24 and f[i - 24] is not None:
                n25[i] += 1
                a25[i] += x > s25 / 25
            if i >= 74 and f[i - 74] is not None:
                n75[i] += 1
                a75[i] += x > s75 / 75
        for i in range(252, n):
            if c[i] is None or f[i - 252] is None:
                continue
            w = [y for y in f[i - 252:i] if y is not None]
            if c[i] > max(w):
                hi[i] += 1
            elif c[i] < min(w):
                lo[i] += 1
    return dict(dates=dates, up=up, down=dn, flat=flat, va=va, above25=[_r(a / m) if m else None for a, m in zip(a25, n25)],
                above75=[_r(a / m) if m else None for a, m in zip(a75, n75)],
                hi=[hi[i] if i >= 252 else None for i in range(n)], lo=[lo[i] if i >= 252 else None for i in range(n)])


def build() -> dict:
    t0 = time.time()
    jq = S.jq_available()
    uni = {u["code"]: u for u in stock.universe()}
    if jq:
        p = _panel_archive()
    else:
        p = B.panel(list(uni), WIN)
        p["v"] = {}
    dates = p["dates"]
    tpx = stock._tpx()
    bench = [tpx.get(d) for d in dates]
    px = {}
    for code in uni:
        if code in p["c"]:
            row = _price_row(p["c"][code], p["v"].get(code), p["va"][code], dates, bench)
            if row:
                px[code] = row
    asof = dates[-1]
    one = stock._Adj([], [])
    if jq:
        cut = (dt.date.fromisoformat(asof) - dt.timedelta(days=3 * 366 + 120)).isoformat()
        adj = _adj_archive(cut)
        fins = _fin_archive(cut, adj, one)
    else:
        adj = {}
        fins = B.fin_all({code: r["close"] for code, r in px.items()}, asof)
    ref_day = max([asof] + [v["last"] for k, v in store.last_dates().items() if v["last"] and k in ("short_pos", "margin")])
    shorts, margin = _shorts(ref_day), _margin(ref_day)
    rows, est = [], {}
    for code, r in px.items():
        f = stock.fin_snapshot(fins.get(code) or {}, r["close"])
        r.update(per=f["per"], pbr=f["pbr"], dy=f["dy"], roe=f["roe"], opm=f["opm"], sales_yoy=f["sales_yoy"], op_yoy=f["op_yoy"],
                 op_fg=f["op_fg"], eq_ratio=f["eq_ratio"], mcap=f["mcap"], short=_r(shorts.get(code), 5), mlr=None, mdays=None,
                 code=code, size=uni[code].get("size", ""))
        an, v = (fins.get(code) or {}).get("analyst") or {}, (fins.get(code) or {}).get("val") or {}
        le = an.get("last_earn") or {}
        r.update(eps_fg=B.sym(v.get("eps_f"), v.get("eps_a")) if v.get("eps_a") and v["eps_a"] > 0 and v.get("eps_f") is not None else None,
                 rev1m=an.get("rev4"), rev3m=an.get("rev13"), tp_up=an.get("tp_up"), rating=_r(an.get("rating_now"), 2), rating_chg=_r(an.get("rating_chg13"), 2),
                 n_est=_r(an.get("n_now"), 0), surp=le.get("surprise"), last_earn=le.get("date"), next_earn=(an.get("next_earn") or {}).get("date"), next_est=(an.get("next_earn") or {}).get("basis", "").startswith("estimated") or None)
        if an.get("dates"):
            est[code] = (an["dates"], an["eps"])
        m = margin.get(code)
        if m and m[2] is not None:
            k = adj.get(code, one)(m[0])
            r["mlr"] = _r(m[2] / m[1], 2) if m[1] else None
            r["mdays"] = _r(m[2] / k / r["vol20"], 1) if r["vol20"] else None
        rows.append([r.get(k) for k in KEYS])
    stocks = [code for code in px if uni[code].get("sector") not in ("Not in TSE-33", "", None)]      # companies: no ETFs, REITs or funds
    breadth = _breadth(dates, [p["c"][code] for code in stocks], [p["va"][code] for code in stocks])
    breadth["n"] = len(stocks)
    return dict(asof=asof, source="J-Quants archive" if jq else "BloombergDB", keys=KEYS, rows=rows, breadth=breadth, est=est,
                built=dt.datetime.now().isoformat(timespec="seconds"), seconds=round(time.time() - t0, 1),
                counts=dict(listings=len(rows), with_financials=sum(1 for r in rows if r[KEYS.index("per")] is not None or r[KEYS.index("pbr")] is not None)))


# ── cache ────────────────────────────────────────────────────────────────────────────────────────────
def _key() -> tuple:
    if S.jq_available():
        src = ("archive", S.iso(S.jq("select max(Date) from eq_prices_daily")[0][0]), S.iso(S.jq("select max(DiscDate) from fin_summary")[0][0]))
    else:
        src = ("bbg",) + tuple(sorted((k, str(v)) for k, v in B.last_dates().items()))
    col = store.last_dates()
    return (VERSION, src, tuple((k, col[k]["last"], col[k]["rows"]) for k in ("short_pos", "margin")))


def _path() -> str:
    return os.path.join(config.DATA, "cache", "screen.pkl")


def table(force: bool = False) -> dict:
    with _lock:
        now = time.time()
        if _state["table"] is not None and not force and now - _state["checked"] < 60:
            return _state["table"]
        key = _key()
        _state["checked"] = now
        if _state["key"] == key and not force:
            return _state["table"]
        tab = None
        if not force:
            try:
                with open(_path(), "rb") as f:
                    k, t = pickle.load(f)
                if k == key:
                    tab = t
            except Exception:  # noqa: BLE001  no cache, or one written by another version
                tab = None
        if tab is None:
            tab = build()
            try:
                os.makedirs(os.path.dirname(_path()), exist_ok=True)
                with open(_path(), "wb") as f:
                    pickle.dump((key, tab), f, protocol=4)
            except OSError:
                pass
        _state.update(key=key, table=tab, gz=gzip.compress(json.dumps({k: v for k, v in tab.items() if k != "est"}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 5))
        return tab


def table_gz() -> bytes:
    table()
    return _state["gz"]


if __name__ == "__main__":
    t = table(force=True)
    print(f"{t['counts']['listings']:,} listings as of {t['asof']} from {t['source']}, built in {t['seconds']} s")
