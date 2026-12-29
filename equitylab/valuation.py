"""Valuation: multiples today and their history, on what was known on each day.

A per-share figure (forecast EPS, last actual EPS, book value, dividend) is a step series: it takes effect on the day
it was disclosed and holds until the next disclosure. A figure with no successor for STALE days is dropped, so a
company that stopped reporting does not keep a multiple for ever. All per-share inputs are on today's split basis,
the same as the price series.
"""
from __future__ import annotations

import bisect
import datetime as dt

STALE = 550                        # days a disclosed figure stays in use when nothing replaces it


def step(cal: list[str], n_px: int, pts: list[tuple]) -> list:
    """pts = [(date, value or None)] in any order → value in force on each day of cal[:n_px], None after."""
    out = [None] * len(cal)
    pts = sorted((p for p in pts if p[0]), key=lambda p: p[0])
    if not pts:
        return out
    dates = [p[0] for p in pts]
    ords = [dt.date.fromisoformat(d).toordinal() for d in dates]
    for i in range(n_px):
        j = bisect.bisect_right(dates, cal[i]) - 1
        if j < 0 or pts[j][1] is None:
            continue
        if dt.date.fromisoformat(cal[i]).toordinal() - ords[j] <= STALE:
            out[i] = pts[j][1]
    return out


def series(cal: list[str], n_px: int, close: list, steps: dict) -> dict:
    """Multiples on the price calendar. steps = dict(eps_f, eps_a, bps, dps), each a list of (date, value)."""
    c = []
    last = None
    for x in close[:n_px]:                                   # a day without a trade is valued at the previous close
        if x is not None:
            last = x
        c.append(last)
    c += [None] * (len(cal) - n_px)
    ef, ea = step(cal, n_px, steps.get("eps_f") or []), step(cal, n_px, steps.get("eps_a") or [])
    bp, dp = step(cal, n_px, steps.get("bps") or []), step(cal, n_px, steps.get("dps") or [])

    def div(num, den, k, pos=True):
        return [round(a / b, k) if a is not None and b is not None and b > 0 and (a > 0 or not pos) else None for a, b in zip(num, den)]

    return dict(pe_f=div(c, ef, 2), pe_a=div(c, ea, 2), pb=div(c, bp, 3), dy=div(dp, c, 5, pos=False),
                eps_f=ef, eps_a=ea, bps=bp, dps=dp)


def kpi(close: float | None, val: dict | None) -> dict:
    """Today's multiples from the latest per-share figures (val, built with the financials)."""
    v = val or {}
    out = dict(per=None, per_basis=None, pbr=None, dy=None, dy_basis=None, roe=v.get("roe"))
    if not close:
        return out
    ef, ea, bps = v.get("eps_f"), v.get("eps_a"), v.get("bps")
    if ef and ef > 0:
        out.update(per=round(close / ef, 2), per_basis=v.get("f_basis"))
    elif ea and ea > 0:
        out.update(per=round(close / ea, 2), per_basis=v.get("a_basis"))
    if bps and bps > 0:
        out["pbr"] = round(close / bps, 2)
    if v.get("dps_f") is not None:
        out.update(dy=round(v["dps_f"] / close, 4), dy_basis=v.get("f_basis"))
    elif v.get("dps_a") is not None:
        out.update(dy=round(v["dps_a"] / close, 4), dy_basis=v.get("a_basis"))
    elif v.get("dy") is not None:
        out.update(dy=round(v["dy"], 4), dy_basis=v.get("dy_basis"))
    return out
