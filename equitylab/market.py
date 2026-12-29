"""The market as a whole, for the start page: indices, sectors, flows by investor type, short selling, margin.

With the J-Quants archive everything comes from its index and market tables. With BloombergDB alone there is one
index (TOPIX) and the sector returns are the capitalisation-weighted mean of the constituents in the screener
table; the flow and short-selling blocks are then absent. Breadth (advancers, new highs, turnover) is part of the
screener table (screen.py), which holds the price panel it needs.

  overview() → dict(asof, source, indices, series, sectors, sector_basis, flows, short, margin, world)
"""
from __future__ import annotations

import os
import json
import threading

from . import config
from . import bbg as B
from . import screen
from . import sources as S
from . import stock
# J-Quants index codes
INDICES = [("0000", "TOPIX", "broad"), ("0500", "TSE Prime Market", "market"), ("0501", "TSE Standard Market", "market"), ("0502", "TSE Growth Market", "market"),
           ("0070", "TSE Growth Market 250", "market"), ("0028", "TOPIX Core30", "size"), ("0029", "TOPIX Large70", "size"), ("002B", "TOPIX Mid400", "size"),
           ("002D", "TOPIX Small", "size"), ("8100", "TOPIX Value", "style"), ("8200", "TOPIX Growth", "style"), ("0075", "TSE REIT", "other")]
SECTOR_FIRST = 0x40                    # 0040 … 0060: the 33 sector indices, in the order of the sector codes
SERIES_DAYS = 1300
WORLD = [("SP500", "S&P 500", "level"), ("VIXCLS", "VIX", "level"), ("DGS10", "US 10-year yield", "yield"), ("DEXJPUS", "USD/JPY", "level"),
         ("DTWEXBGS", "US dollar index (broad)", "level"), ("DCOILWTICO", "WTI crude", "level"), ("IRLTLT01JPM156N", "Japan 10-year yield (monthly)", "yield")]
FLOWS = [("Frgn", "Foreigners"), ("Ind", "Individuals"), ("InvTr", "Investment trusts"), ("TrstBnk", "Trust banks"), ("BusCo", "Business corporations"), ("Prop", "Proprietary")]

_state: dict = dict(key=None, out=None)
_lock = threading.Lock()


def _r(x, n=4):
    return round(x, n) if x is not None else None


def returns(d: list[str], c: list[float]) -> dict:
    """Returns of one series to its last value: 1D, 1W, 1M, 3M, YTD, 1Y (trading days: 1, 5, 21, 63, 252)."""
    n = len(c)
    if n < 2:
        return {}
    last = c[-1]

    def back(k):
        return _r(last / c[-1 - k] - 1) if n > k and c[-1 - k] else None

    y0 = max((i for i in range(n) if d[i] < d[-1][:4] + "-01-01"), default=None)
    return dict(r1d=back(1), r1w=back(5), r1m=back(21), r3m=back(63), ytd=_r(last / c[y0] - 1) if y0 is not None and c[y0] else None, r1y=back(252))


def _archive() -> dict:
    by: dict[str, tuple] = {}
    for code, d, c in S.jq("select Code, Date, C from idx_daily where C is not null order by Code, Date"):
        x = by.setdefault(code, ([], []))
        x[0].append(S.iso(d))
        x[1].append(float(c))
    indices, series = [], {}
    for code, name, group in INDICES:
        if code in by:
            d, c = by[code]
            indices.append(dict(code=code, name=name, group=group, last=c[-1], date=d[-1], **returns(d, c)))
            series[code] = dict(d=d[-SERIES_DAYS:], c=c[-SERIES_DAYS:])
    names = [S.sector_en(nm) for _, nm in S.jq("select distinct S33, S33Nm from eq_master where S33 <> '9999' order by S33")]
    sectors, sector_series = [], {}
    for i, name in enumerate(names):
        code = f"{SECTOR_FIRST + i:04X}"
        if code in by:
            d, c = by[code]
            sectors.append(dict(code=code, name=name, last=c[-1], **returns(d, c)))
            sector_series[code] = dict(d=d[-SERIES_DAYS:], c=c[-SERIES_DAYS:])
    asof = by["0000"][0][-1] if "0000" in by else None

    cols = ", ".join(f"{k}Bal" for k, _ in FLOWS)
    weeks = S.jq(f"select StDate, EnDate, {cols} from mkt_investor_types where Section = 'TSEPrime' order by EnDate desc limit 52")[::-1]
    flows = dict(section="TSE Prime", start=[S.iso(w[0]) for w in weeks], end=[S.iso(w[1]) for w in weeks],
                 series=[dict(name=label, data=[S.num(w[2 + j]) * 1000 if S.num(w[2 + j]) is not None else None for w in weeks]) for j, (_, label) in enumerate(FLOWS)])

    rows = S.jq("""select Date, sum(SellExShortVa), sum(ShrtWithResVa), sum(ShrtNoResVa) from mkt_short_ratio
                   group by Date order by Date desc limit 520""")[::-1]
    ratio = [_r((b + c) / (a + b + c)) if a is not None and (a + b + c) else None for _, a, b, c in rows]
    last_day = rows[-1][0] if rows else None
    by_sec = []
    if last_day:
        code_name = {c: S.sector_en(nm) for c, nm in S.jq("select distinct S33, S33Nm from eq_master")}
        recent = S.jq("""select S33, Date, SellExShortVa, ShrtWithResVa, ShrtNoResVa from mkt_short_ratio
                         where Date in (select distinct Date from mkt_short_ratio order by Date desc limit 20)""")
        acc: dict = {}
        for s33, d, a, b, c in recent:
            x = acc.setdefault(s33, [0.0, 0.0, None])
            x[0] += (b or 0) + (c or 0)
            x[1] += (a or 0) + (b or 0) + (c or 0)
            if d == last_day and (a or 0) + (b or 0) + (c or 0):
                x[2] = ((b or 0) + (c or 0)) / ((a or 0) + (b or 0) + (c or 0))
        by_sec = [dict(name=code_name.get(k, k), last=_r(v[2]), avg20=_r(v[0] / v[1]) if v[1] else None) for k, v in acc.items() if code_name.get(k) not in (None, "Not in TSE-33")]
    short = dict(dates=[S.iso(r[0]) for r in rows], ratio=ratio, sectors=by_sec)

    mg = S.jq("select Date, sum(LongVal), sum(ShrtVal) from eq_margin_interest where LongVal is not null group by Date order by Date")
    margin = dict(dates=[S.iso(r[0]) for r in mg], long=[S.num(r[1]) for r in mg], short=[S.num(r[2]) for r in mg])

    world = []
    for sid, label, kind in WORLD:
        v = S.jq("select Date, Value from mac_fred where SeriesId = ? and Value is not null order by Date desc limit 260", [sid])[::-1]
        if len(v) < 2:
            continue
        d, c = [S.iso(r[0]) for r in v], [float(r[1]) for r in v]
        monthly = "monthly" in label

        def chg(k, d=d, c=c, kind=kind):
            if len(c) <= k:
                return None
            return _r(c[-1] - c[-1 - k], 3) if kind == "yield" else _r(c[-1] / c[-1 - k] - 1)

        world.append(dict(name=label, kind=kind, last=c[-1], date=d[-1], c1=chg(1), c2=chg(3 if monthly else 21), c3=chg(12 if monthly else 252 if len(c) > 252 else len(c) - 1),
                          monthly=monthly, spark=c[-(24 if monthly else 250):]))
    return dict(asof=asof, source="J-Quants archive", indices=indices, series=series, sectors=sectors, sector_series=sector_series, sector_basis="TSE sector indices",
                flows=flows, short=short, margin=margin, world=world)


# Bloomberg tickers (BloombergDB series). A series that is not held is left out.
BBG_INDICES = [("TPX Index", "TOPIX", "broad"), ("NKY Index", "Nikkei 225", "broad"), ("MXJP Index", "MSCI Japan", "broad"), ("TSEREIT Index", "TSE REIT", "other"),
               ("SPX Index", "S&P 500", "global"), ("NDX Index", "Nasdaq 100", "global"), ("SX5E Index", "Euro Stoxx 50", "global"), ("HSI Index", "Hang Seng", "global")]
BBG_SECTORS = [("TPFISH", "Fishery, Agriculture & Forestry"), ("TPMINN", "Mining"), ("TPCONT", "Construction"), ("TPFOOD", "Foods"), ("TPTEXT", "Textiles & Apparels"),
               ("TPPAPR", "Pulp & Paper"), ("TPNCHM", "Chemicals"), ("TPPHRM", "Pharmaceutical"), ("TPOIL", "Oil & Coal Products"), ("TPRUBB", "Rubber Products"),
               ("TPGLAS", "Glass & Ceramics Products"), ("TPIRON", "Iron & Steel"), ("TPNMET", "Nonferrous Metals"), ("TPMETL", "Metal Products"), ("TPMACH", "Machinery"),
               ("TPELMH", "Electric Appliances"), ("TPTRAN", "Transportation Equipment"), ("TPPREC", "Precision Instruments"), ("TPPROD", "Other Products"),
               ("TPELEC", "Electric Power & Gas"), ("TPLAND", "Land Transportation"), ("TPMART", "Marine Transportation"), ("TPAIR", "Air Transportation"),
               ("TPWARE", "Warehousing & Harbor Transportation"), ("TPCOMM", "Information & Communication"), ("TPWSAL", "Wholesale Trade"), ("TPRETL", "Retail Trade"),
               ("TPNBNK", "Banks"), ("TPSECR", "Securities & Commodity Futures"), ("TPINSU", "Insurance"), ("TPFINC", "Other Financing Business"), ("TPREAL", "Real Estate"),
               ("TPSERV", "Services")]
BBG_WORLD = [("USDJPY Curncy", "USD/JPY", "level"), ("EURJPY Curncy", "EUR/JPY", "level"), ("DXY Curncy", "US dollar index", "level"), ("GTJPY10Y Govt", "Japan 10-year yield", "yield"),
             ("USGG10YR Index", "US 10-year yield", "yield"), ("VIX Index", "VIX", "level"), ("MOVE Index", "MOVE (rate volatility)", "level"), ("CL1 Comdty", "WTI crude", "level"),
             ("GC1 Comdty", "Gold", "level")]


def _wanted():
    """Series listed in bloomberg\\wanted.json join the lists: they show once BloombergDB holds them."""
    try:
        with open(os.path.join(config.ROOT, "bloomberg", "wanted.json"), encoding="utf-8") as f:
            rows = json.load(f).get("series") or []
    except (OSError, ValueError):
        return
    have = {t for t, _, _ in BBG_INDICES} | {t for t, _, _ in BBG_WORLD}
    for r in rows:
        tk, name = r.get("ticker"), r.get("name")
        if not tk or not name or tk in have:
            continue
        if r.get("show") == "index":
            BBG_INDICES.append((tk, name, r.get("group") or "other"))
        elif r.get("show") == "world":
            BBG_WORLD.append((tk, name, r.get("kind") or "level"))


_wanted()


def bbg_series(tickers: list[str]) -> dict[str, tuple[list, list]]:
    """ticker → (dates, values) for the BloombergDB series that are held."""
    out: dict[str, tuple[list, list]] = {}
    for r in sorted(B._records(B.mod().get_series, list(tickers)), key=lambda r: str(r.get("obs_date"))):
        d, v = B.iso(r.get("obs_date")), B.num(r.get("value"))
        if d and v is not None:
            x = out.setdefault(r.get("series_id"), ([], []))
            if not x[0] or x[0][-1] != d:
                x[0].append(d)
                x[1].append(v)
    return out


SEGMENTS = (("Prime", "MKT Prime"), ("Standard", "MKT Stand"), ("Growth", "MKT Growth"))


def _segments() -> list[tuple]:
    """(code, name, dates, levels) of the three market segments, built from their constituents: no index of them is held.
    Each day's return is the constituents' weighted by their capitalisation the day before (today's capitalisation carried
    back with the price), chained from 100 at the start of the price panel."""
    try:
        from . import day
        p = day._panel()
    except Exception:  # noqa: BLE001  the page stands without them
        return []
    dates, last, out = p["dates"], len(p["dates"]) - 1, []
    for seg, code in SEGMENTS:
        rows = [(p["c"][c], p["mcap"][c] / p["c"][c][last]) for c, u in p["uni"].items()
                if u.get("market") == seg and u.get("sector") not in ("Not in TSE-33", "", None) and p["mcap"].get(c) and p["c"].get(c) and p["c"][c][last]]
        if len(rows) < 20:
            continue
        lv = [100.0]
        for i in range(1, last + 1):
            num = den = 0.0
            for c, sh in rows:
                a, b = c[i - 1], c[i]
                if a and b:
                    num += sh * (b - a)
                    den += sh * a
            lv.append(lv[-1] * (1 + num / den) if den else lv[-1])
        out.append((code, f"TSE {seg} (constituents)", dates, [round(v, 4) for v in lv]))
    return out


def _bbg() -> dict:
    by = bbg_series([t for t, _, _ in BBG_INDICES] + [t + " Index" for t, _ in BBG_SECTORS] + [t for t, _, _ in BBG_WORLD])
    tpx = stock._tpx()
    d = sorted(tpx)
    c = [tpx[k] for k in d]
    asof = d[-1] if d else None
    indices, series = [], {}
    for tk, name, group in BBG_INDICES:
        if tk in by and len(by[tk][0]) > 1:
            dd, cc = by[tk]
            code = "0000" if tk == "TPX Index" else tk         # the page keys TOPIX as 0000 in both modes
            indices.append(dict(code=code, name=name, group=group, last=cc[-1], date=dd[-1], **returns(dd, cc)))
            series[code] = dict(d=dd[-SERIES_DAYS:], c=cc[-SERIES_DAYS:])
    if "0000" not in series and len(c) > 1:
        indices.insert(0, dict(code="0000", name="TOPIX", group="broad", last=c[-1], date=d[-1], **returns(d, c)))
        series["0000"] = dict(d=d[-SERIES_DAYS:], c=c[-SERIES_DAYS:])
    for code, name, dd, cc in _segments():
        indices.append(dict(code=code, name=name, group="market", last=cc[-1], date=dd[-1], **returns(dd, cc)))
        series[code] = dict(d=dd, c=cc)
    world = []
    for tk, label, kind in BBG_WORLD:
        if tk in by and len(by[tk][0]) > 1:
            dd, cc = by[tk]
            dd, cc = dd[-260:], cc[-260:]

            def chg(k, cc=cc, kind=kind):
                if len(cc) <= k:
                    return None
                return _r(cc[-1] - cc[-1 - k], 3) if kind == "yield" else _r(cc[-1] / cc[-1 - k] - 1)

            world.append(dict(name=label, kind=kind, last=cc[-1], date=dd[-1], c1=chg(1), c2=chg(21), c3=chg(252 if len(cc) > 252 else len(cc) - 1), monthly=False, spark=cc[-250:]))
    idx_sectors = [dict(code=t + " Index", name=name, last=by[t + " Index"][1][-1], **returns(*by[t + " Index"])) for t, name in BBG_SECTORS if t + " Index" in by and len(by[t + " Index"][0]) > 1]
    if len(idx_sectors) >= 30:
        return dict(asof=asof, source="BloombergDB", indices=indices, series=series, sectors=idx_sectors, sector_basis="TOPIX sector indices",
                    sector_series={x["code"]: dict(d=by[x["code"]][0][-SERIES_DAYS:], c=by[x["code"]][1][-SERIES_DAYS:]) for x in idx_sectors},
                    flows=None, short=None, margin=None, world=world)
    t = screen.table()
    k = {name: i for i, name in enumerate(t["keys"])}
    uni = {u["code"]: u for u in stock.universe()}
    acc: dict = {}
    fields = (("r1d", "chg"), ("r1w", "r1w"), ("r1m", "r1m"), ("r3m", "r3m"), ("ytd", "ytd"), ("r1y", "r1y"))
    for row in t["rows"]:
        sec, w = (uni.get(row[k["code"]]) or {}).get("sector"), row[k["mcap"]]
        if not sec or sec == "Not in TSE-33" or not w:
            continue
        a = acc.setdefault(sec, {f: [0.0, 0.0] for f, _ in fields})
        for f, col in fields:
            x = row[k[col]]
            if x is not None and x > -1:
                w0 = w / (1 + x)                               # capitalisation at the start of the period, as an index weights it
                a[f][0] += w0 * x
                a[f][1] += w0
    sectors = [dict(name=sec, last=None, **{f: _r(v[0] / v[1]) if v[1] else None for f, v in a.items()}) for sec, a in sorted(acc.items())]
    return dict(asof=asof, source="BloombergDB", indices=indices, series=series,
                sectors=sectors, sector_series={}, sector_basis="constituents weighted by capitalisation at the start of each period", flows=None, short=None, margin=None, world=world)


def overview() -> dict:
    jq = S.jq_available()
    key = ("archive", S.jq("select max(Date) from idx_daily")[0][0], S.jq("select max(Date) from mac_fred")[0][0]) if jq else ("bbg", str(B.last_dates()), screen.table()["built"])
    with _lock:
        if _state["key"] != key:
            _state.update(key=key, out=_archive() if jq else _bbg())
        return _state["out"]
