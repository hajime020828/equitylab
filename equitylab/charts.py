"""Bars of many listings at once, for the chart wall.

  bars(codes, days, kind) → dict(dates, weekly, lead, rows={code: [o, h, l, c, v]}, missing)

Every listing is on the same calendar (None where it did not trade). Prices and volume are split-adjusted to the last
day held, as on the stock page. Past WEEKLY_FROM days the bars are weekly (first open, highest high, lowest low, last
close, summed volume of each ISO week). `lead` bars before the window asked for are included so that the moving
averages exist from its first day. kind="index" reads the index table of the archive (no volume).
"""
from __future__ import annotations

import datetime as dt
import re

from . import bbg as B
from . import sources as S
MAX_CODES = 60
MAX_DAYS = 1300
WEEKLY_FROM = 520
LEAD_DAILY, LEAD_WEEKLY = 135, 26          # the longest average drawn: 75 days, or 26 weeks when the page turns daily bars weekly
_CODE = re.compile(r"^[0-9A-Z]{4}$")
_SERIES = re.compile(r"^[0-9A-Z]{1,12}( [A-Za-z]{3,6})?$")      # an index: an archive code (0000) or a Bloomberg ticker (NKY Index)


def _r(x, n=2):
    return None if x is None else round(x, n)


def _archive(codes: list[str], n: int, index: bool) -> tuple[list[str], dict]:
    table = "idx_daily" if index else "eq_prices_daily"
    days = [r[0] for r in S.jq(f"select Date from {table} group by Date order by Date desc limit {int(n)}")][::-1]
    if not days:
        return [], {}
    idx, m = {d: i for i, d in enumerate(days)}, len(days)
    marks = ",".join("?" * len(codes))
    out = {c: [[None] * m for _ in range(5)] for c in codes}
    if index:
        for code, d, o, h, lo, c in S.jq(f"select Code, Date, O, H, L, C from idx_daily where Code in ({marks}) and Date >= ?", codes + [days[0]]):
            x, i = out[code], idx[d]
            x[0][i], x[1][i], x[2][i], x[3][i] = o, h, lo, c
        return [S.iso(d) for d in days], out
    fac = {c: [None] * m for c in codes}
    for code, d, o, h, lo, c, v, f in S.jq(f"select Code, Date, O, H, L, C, Vo, AdjFactor from eq_prices_daily where Code in ({marks}) and Date >= ?",
                                           [c + "0" for c in codes] + [days[0]]):
        x, i = out[code[:4]], idx[d]
        x[0][i], x[1][i], x[2][i], x[3][i], x[4][i] = o, h, lo, c, v
        fac[code[:4]][i] = f
    for code, x in out.items():
        k, f = 1.0, fac[code]
        for i in range(m - 1, -1, -1):                         # factor of a day = product of the adjustment factors after it
            if k != 1.0:
                for j in range(4):
                    if x[j][i] is not None:
                        x[j][i] = x[j][i] * k
                if x[4][i] is not None:
                    x[4][i] = x[4][i] / k
            a = f[i]
            if a and a > 0 and a != 1.0:
                k *= a
    return [S.iso(d) for d in days], out


def _bbg(codes: list[str], n: int) -> tuple[list[str], dict]:
    end = dt.date.fromisoformat(B.last()) if B.last() else dt.date.today()         # the database may end well before today
    start = (end - dt.timedelta(days=int(n * 1.6) + 30)).isoformat()
    by: dict[str, dict] = {c: {} for c in codes}
    back = {B.tk(c): c for c in codes}
    for r in B._records(B.mod().get_prices, list(back), start=start, adjust=True):
        day, code = B.iso(r.get("date")), back.get(r.get("ticker"))
        if day and code:
            by[code][day] = [B.num(r.get(k)) for k in ("open", "high", "low", "close", "volume")]
    days = sorted({d for x in by.values() for d in x})[-n:]
    out = {}
    for c in codes:
        rows = [by[c].get(d) or [None] * 5 for d in days]
        out[c] = [[r[j] for r in rows] for j in range(5)]
    return days, out


def _bbg_index(codes: list[str], n: int) -> tuple[list[str], dict]:
    """BloombergDB series hold one value a day: the close only."""
    from . import market
    by = market.bbg_series(["TPX Index" if c == "0000" else c for c in codes if not c.startswith("MKT ")])
    if any(c.startswith("MKT ") for c in codes):                # the market segments are built from constituents, not held as series
        made = market.overview()["series"]
        by.update({c: (made[c]["d"], made[c]["c"]) for c in codes if c in made})
    days = sorted({d for x in by.values() for d in x[0]})[-n:]
    out = {}
    for c in codes:
        dd, cc = by.get("TPX Index" if c == "0000" else c, ([], []))
        m = dict(zip(dd, cc))
        out[c] = [[None] * len(days), [None] * len(days), [None] * len(days), [m.get(d) for d in days], [None] * len(days)]
    return days, out


def _weekly(dates: list[str], rows: dict) -> tuple[list[str], dict]:
    groups: list[list[int]] = []
    last = None
    for i, d in enumerate(dates):
        k = dt.date.fromisoformat(d).isocalendar()[:2]
        if k != last:
            groups.append([])
            last = k
        groups[-1].append(i)
    out = {}
    for code, (o, h, lo, c, v) in rows.items():
        w = [[], [], [], [], []]
        for g in groups:
            ok = [i for i in g if c[i] is not None]
            hs, ls, vs = [h[i] for i in ok if h[i] is not None], [lo[i] for i in ok if lo[i] is not None], [v[i] for i in ok if v[i] is not None]
            w[0].append(next((o[i] for i in ok if o[i] is not None), None))
            w[1].append(max(hs) if hs else None)
            w[2].append(min(ls) if ls else None)
            w[3].append(c[ok[-1]] if ok else None)
            w[4].append(sum(vs) if vs else None)
        out[code] = w
    return [dates[g[-1]] for g in groups], out


def bars(codes: list[str], days: int = 250, kind: str = "stock") -> dict:
    index = kind == "index"
    codes = list(dict.fromkeys(c.strip() if index else c.strip().upper() for c in codes if c and c.strip()))
    if not codes:
        raise ValueError("no codes")
    if len(codes) > MAX_CODES:
        raise ValueError(f"at most {MAX_CODES} codes in one request")
    if any(not (_SERIES if index else _CODE).match(c) for c in codes):
        raise ValueError("a code is four letters or digits")
    days = max(20, min(int(days), MAX_DAYS))
    weekly = days > WEEKLY_FROM
    n = days + (LEAD_WEEKLY * 5 + 5 if weekly else LEAD_DAILY)
    if S.jq_available():
        dates, rows = _archive(codes, n, index)
    elif index:
        dates, rows = _bbg_index(codes, n)
    else:
        dates, rows = _bbg(codes, n)
    shown = min(days, len(dates))
    if weekly:
        shown = len({dt.date.fromisoformat(d).isocalendar()[:2] for d in dates[-days:]})
        dates, rows = _weekly(dates, rows)
    missing = [c for c, x in rows.items() if all(v is None for v in x[3])]
    out = {c: [[_r(v) for v in x[j]] for j in range(4)] + [[_r(v, 0) for v in x[4]]] for c, x in rows.items() if c not in missing}
    return dict(dates=dates, weekly=weekly, lead=max(0, len(dates) - shown), rows=out, missing=missing)
