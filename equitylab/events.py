"""Market calendar: the dates a desk watches, on one page.

  calendar(start=None, end=None, uni="t500") → dict(today, start, end, events, earnings, closed, coverage, basis)

Every event says where its date comes from (`src`):
  rule   computed here from a standing rule: TSE holidays, SQ, the last day with rights, index changes that take effect
         on a fixed day (TOPIX month-end, Nikkei 225 April / October, FTSE third Friday), US option expiry
  file   dates an institution publishes ahead (central banks, statistics, index reviews), each row with the address of
         the institution's own page. They are kept in the market-calendar repository (C:\\MarketCalendar), whose weekly
         job re-reads those pages; refresh() pulls it when the server starts. ref\\calendar.csv is the copy used where
         that repository is not on the machine. data\\calendar.csv, when there is one, holds the desk's own rows
  data   BloombergDB (earnings announcements) and the holiday watch (closures of overseas exchanges)

A rule can be overtaken by an announcement (an emergency closure, a moved review): the rule rows are a schedule, not a
confirmation. Dates are local dates; `time` is the local time and `jst` the same moment in Tokyo.
"""
from __future__ import annotations

import csv
import datetime as dt
import functools
import os
import sqlite3
import subprocess
import threading

from . import config

D = dt.date
ONE = dt.timedelta(days=1)
FIRST_YEAR = 2022                      # the holiday rules below are those in force from 2022 (2020 and 2021 had moved holidays)
CATS = {"policy": "Central banks", "econ": "Economic data", "deriv": "Derivatives", "index": "Index changes", "corp": "Rights and dividends",
        "holiday": "Market closures", "other": "Other"}
EXCH = {"NYSE": ("US", "NYSE"), "LSE": ("EU", "LSE"), "XETRA": ("EU", "Xetra"), "EURONEXT": ("EU", "Euronext"), "HKEX": ("AS", "Hong Kong"),
        "CHINA": ("AS", "China A"), "CONNECT": ("AS", "Stock Connect"), "KRX": ("AS", "Korea"), "TWSE": ("AS", "Taiwan"), "SGX": ("AS", "Singapore"),
        "ASX": ("AS", "Australia")}
_lock = threading.Lock()
_cache: dict = {}


# ── the Tokyo business calendar ──
def _nth(y: int, m: int, wd: int, n: int) -> D:
    """The n-th given weekday (Monday = 0) of a month."""
    d = D(y, m, 1)
    return d + dt.timedelta(days=(wd - d.weekday()) % 7 + 7 * (n - 1))


def _last(y: int, m: int, wd: int) -> D:
    d = D(y + (m == 12), m % 12 + 1, 1) - ONE
    return d - dt.timedelta(days=(d.weekday() - wd) % 7)


@functools.lru_cache(maxsize=None)
def jp_holidays(y: int) -> dict[D, str]:
    """National holidays of Japan by the Act on National Holidays, with substitute and sandwiched days."""
    if y < FIRST_YEAR:
        raise ValueError(f"The calendar starts in {FIRST_YEAR}")
    e = y - 1980
    base = {D(y, 1, 1): "New Year's Day", _nth(y, 1, 0, 2): "Coming of Age Day", D(y, 2, 11): "National Foundation Day", D(y, 2, 23): "Emperor's Birthday",
            D(y, 3, int(20.8431 + 0.242194 * e - e // 4)): "Vernal Equinox Day", D(y, 4, 29): "Showa Day", D(y, 5, 3): "Constitution Day",
            D(y, 5, 4): "Greenery Day", D(y, 5, 5): "Children's Day", _nth(y, 7, 0, 3): "Marine Day", D(y, 8, 11): "Mountain Day",
            _nth(y, 9, 0, 3): "Respect for the Aged Day", D(y, 9, int(23.2488 + 0.242194 * e - e // 4)): "Autumnal Equinox Day",
            _nth(y, 10, 0, 2): "Sports Day", D(y, 11, 3): "Culture Day", D(y, 11, 23): "Labour Thanksgiving Day"}
    h = dict(base)
    for d in sorted(base):                                       # a holiday on a Sunday moves to the next day that is not one
        if d.weekday() == 6:
            s = d + ONE
            while s in base:
                s += ONE
            h[s] = f"{base[d]} (observed)"
    for d in sorted(base):                                       # a day between two holidays is a holiday
        m = d + ONE
        if m not in h and m + ONE in base and m.weekday() != 6:
            h[m] = "Citizens' holiday"
    return h


def closed(d: D) -> str | None:
    """Why the Tokyo Stock Exchange does not trade on the day; None when it does."""
    if d.weekday() >= 5:
        return "Weekend"
    name = jp_holidays(d.year).get(d)
    if name is None and ((d.month == 1 and d.day <= 3) or (d.month, d.day) == (12, 31)):
        return "Year-end and New Year holiday"
    return name


def on_or_before(d: D) -> D:
    while closed(d):
        d -= ONE
    return d


def on_or_after(d: D) -> D:
    while closed(d):
        d += ONE
    return d


def shift(d: D, n: int) -> D:
    """n sessions after (before, when negative) the day."""
    step = ONE if n > 0 else -ONE
    for _ in range(abs(n)):
        d += step
        while closed(d):
            d += step
    return d


def _month_end(y: int, m: int) -> D:
    return D(y + (m == 12), m % 12 + 1, 1) - ONE


# ── the same moment in Tokyo ──
def _us_dst(d: D) -> bool:
    return _nth(d.year, 3, 6, 2) <= d < _nth(d.year, 11, 6, 1)


def _eu_dst(d: D) -> bool:
    return _last(d.year, 3, 6) <= d < _last(d.year, 10, 6)


def _jst(d: D, time: str, tz: str) -> str:
    """'21:30' or '03:00 +1d': the local time of an event as the clock in Tokyo shows it."""
    if not time or tz in ("", "JST"):
        return time
    ahead = {"ET": 13 if _us_dst(d) else 14, "CET": 7 if _eu_dst(d) else 8, "UK": 8 if _eu_dst(d) else 9}.get(tz)
    if ahead is None:
        return ""
    h, m = (int(x) for x in time.split(":"))
    h += ahead
    return f"{h % 24:02d}:{m:02d}" + (f" +{h // 24}d" if h >= 24 else "")


def _ev(d: D, cat: str, region: str, imp: int, title: str, note: str = "", time: str = "", tz: str = "JST", src: str = "rule", url: str = "", series: str = "") -> dict:
    return dict(date=d.isoformat(), time=time, tz=tz if time else "", jst=_jst(d, time, tz), cat=cat, region=region, imp=imp, title=title, note=note, src=src, url=url,
                series=series)


# ── dates that follow a standing rule ──
_MON = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


# TOPIX: the periodic review of constituents takes effect on the last business day of October; the first was 2026, the second
# is 2028 (none in 2027), yearly after that. Names not re-selected in 2026 are reduced in steps on these month-ends.
TOPIX_STEPS = {(2026, 10): 1, (2027, 1): 2, (2027, 4): 3, (2027, 7): 4, (2027, 10): 5}
FFW_FY = {10: "January to March", 1: "April to June", 4: "July to September", 7: "October to December"}


def _rules(y: int, us_shut: frozenset = frozenset()) -> list[dict]:
    out = []
    for m in range(1, 13):
        # Special quotation: the second Friday, the session before when that is a holiday; the contract stops trading the session before
        sq = on_or_before(_nth(y, m, 4, 2))
        major = m % 3 == 0
        out.append(_ev(sq, "deriv", "JP", 3 if major else 2, "Major SQ" if major else "SQ",
                       f"{_MON[m]} contracts settle at the special quotation, built from the opening prices of the Nikkei 225 constituents. "
                       f"{'Futures and options' if major else 'Options and mini futures'}; last trading day {shift(sq, -1).isoformat()}.", time="09:00"))
        # rights: settlement is two sessions after the trade, so the last day to buy with rights is two sessions before the record date
        rec = on_or_before(_month_end(y, m))
        imp = 3 if m == 3 else 2 if m in (6, 9, 12) else 1
        out.append(_ev(shift(rec, -2), "corp", "JP", imp, f"Last day with rights ({_MON[m][:3]})",
                       f"Last session to buy and be on the register at the {_MON[m]} record date ({_month_end(y, m).isoformat()}): dividends, shareholder benefits, voting rights."))
        out.append(_ev(shift(rec, -1), "corp", "JP", imp, f"Ex-rights day ({_MON[m][:3]})", f"Shares bought from today carry no right to the {_MON[m]} record date."))
        # TOPIX: changes take effect on the last business day of the month, so index funds trade at the close of the session before
        eff = rec
        if m in (1, 4, 7, 10):
            review = m == 10 and (y == 2026 or y >= 2028)
            step = TOPIX_STEPS.get((y, m))
            what = "TOPIX free-float review" + (" and periodic constituent review" if review else "")
            note = (f"Periodic review of free-float weights of companies with fiscal years ending {FFW_FY[m]}" + (", the annual review of constituents" if review else "") +
                    (f", step {step} of the reduction of names not re-selected in October 2026" if step else "") +
                    f", with the month's other changes. Effective {eff.isoformat()}; index funds trade at this close." +
                    (" No periodic constituent review this year: the second is October 2028." if m == 10 and not review else ""))
            out.append(_ev(shift(eff, -1), "index", "JP", 3, what + ": trade at the close", note, time="15:30"))
            out.append(_ev(shift(D(y, m, 1) - ONE, 5), "index", "JP", 2, what + " announced",
                           f"Published on the fifth business day of the month on the JPX website; effective {eff.isoformat()}."))
        else:
            out.append(_ev(shift(eff, -1), "index", "JP", 1, "TOPIX month-end changes: trade at the close",
                           f"Changes in shares and new constituents of the month take effect {eff.isoformat()}; index funds trade at this close.", time="15:30"))
        # US listed options: the third Friday; four times a year index futures and options expire with them
        fri = ox = _nth(y, m, 4, 3)
        while ox.weekday() >= 5 or ox.isoformat() in us_shut:       # a third Friday on which New York is shut: the session before
            ox -= ONE
        out.append(_ev(ox, "deriv", "US", 2 if major else 1, "US triple witching" if major else "US options expiry",
                       "Monthly equity and index options expire on the third Friday" + (", index futures with them" if major else "") +
                       (f"; New York is closed on {fri.isoformat()}, so the session before." if ox != fri else "."), src="rule"))
        # FTSE: changes are implemented after the close of the third Friday of March, June, September and December, effective the Monday
        if major:
            half = m in (3, 9)
            out.append(_ev(on_or_before(fri), "index", "JP", 2 if half else 1, f"FTSE {'semi-annual' if half else 'quarterly'} review: trade at the close",
                           "FTSE Global Equity Index Series: " + ("regional review of constituents" if half else "shares and free-float changes") +
                           f", implemented after the close of the third Friday and effective {(fri + 3 * ONE).isoformat()}. By the standing rule; FTSE's own schedule can differ.",
                           time="15:30"))
    # Nikkei 225: the periodic review takes effect on the first business day of April and October
    for m in (4, 10):
        eff = on_or_after(D(y, m, 1))
        out.append(_ev(shift(eff, -1), "index", "JP", 3, "Nikkei 225 periodic review: trade at the close",
                       f"Constituent changes of the {'spring' if m == 4 else 'autumn'} review take effect on the first business day of the month ({eff.isoformat()}); "
                       "index funds trade at this close. Nikkei announces the changes some weeks ahead, on no fixed date, and can move the day.", time="15:30"))
    first, last = on_or_after(D(y, 1, 4)), on_or_before(D(y, 12, 30))
    out.append(_ev(first, "other", "JP", 1, "First session of the year", "Daihakkai."))
    out.append(_ev(last, "other", "JP", 1, "Last session of the year", "Dainokai."))
    return out


# ── dates entered from the institutions' pages ──
COLS = ("date", "time", "tz", "region", "cat", "imp", "series", "title", "note", "url")
USER_FILE = os.path.join(config.DATA, "calendar.csv")
LIVE_FILE = os.path.join(config.CALENDAR_REPO, "ref", "calendar.en.csv")


def _published() -> tuple[str, str]:
    """The file of published dates and what to call it on the page."""
    if os.path.isfile(LIVE_FILE):
        return LIVE_FILE, f"{LIVE_FILE}, re-read from the institutions' pages every week"
    return os.path.join(config.REF, "calendar.csv"), "ref\\calendar.csv, the copy shipped with the app (the market-calendar repository is not on this machine)"


def refresh() -> None:
    """Pull the market-calendar repository so the published dates are this week's. Quiet when it cannot."""
    if not os.path.isdir(os.path.join(config.CALENDAR_REPO, ".git")):
        return
    try:
        subprocess.run(["git", "-C", config.CALENDAR_REPO, "pull", "--ff-only", "-q"], capture_output=True, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        pass


def _file_rows() -> list[dict]:
    out = []
    for path, src in ((_published()[0], "file"), (USER_FILE, "own")):
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(x for x in f if x.strip() and not x.startswith("#")):
                try:
                    d = D.fromisoformat((r.get("date") or "").strip())
                except ValueError:
                    continue
                cat = (r.get("cat") or "other").strip()
                out.append(_ev(d, cat if cat in CATS else "other", (r.get("region") or "JP").strip(), int(r.get("imp") or 2), (r.get("title") or "").strip(),
                               (r.get("note") or "").strip(), (r.get("time") or "").strip(), (r.get("tz") or "JST").strip() or "JST", src, (r.get("url") or "").strip(),
                               (r.get("series") or "").strip()))
    return out


# ── closures of overseas exchanges: the holiday watch when it is on this machine, otherwise the copy shipped in ref\ ──
def _holiday_rows(start: str, end: str) -> tuple[list[tuple], str]:
    if os.path.isfile(config.HOLIDAYS_DB):
        try:
            con = sqlite3.connect(f"file:{config.HOLIDAYS_DB}?mode=ro", uri=True)
            try:
                rows = con.execute("select exchange, date, kind, name from holidays where removed_at is null and date between ? and ?", (start, end)).fetchall()
                last = con.execute("select max(date) from holidays where removed_at is null").fetchone()[0]
            finally:
                con.close()
            return rows, f"holiday watch, entered to {last}"
        except sqlite3.Error:
            pass
    path = os.path.join(config.REF, "holidays.csv")
    if not os.path.isfile(path):
        return [], ""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [(r["exchange"], r["date"], r["kind"], r["name"]) for r in csv.DictReader(f)]
    last = max((r[1] for r in rows), default="")
    return [r for r in rows if start <= r[1] <= end], f"ref\\holidays.csv, entered to {last}"


def _holidays(rows: list[tuple]) -> list[dict]:
    grp: dict = {}
    for ex, d, kind, name in rows:
        if ex in EXCH:
            grp.setdefault((d, EXCH[ex][0], kind), []).append((EXCH[ex][1], name or ""))
    out = []
    for (d, region, kind), v in sorted(grp.items()):
        v.sort(key=lambda x: [e[1] for e in EXCH.values()].index(x[0]))
        names = {n for _, n in v}
        title = " · ".join(x for x, _ in v) + (" closed" if kind == "full" else " early close")
        us = region == "US" and kind == "full"
        out.append(_ev(D.fromisoformat(d), "holiday", region, 2 if us else 1, title, next(iter(names)) if len(names) == 1 else "; ".join(f"{x}: {n}" for x, n in v), src="data"))
    return out


# ── earnings announcements (BloombergDB) ──
def _earnings(uni: str, start: str, end: str) -> tuple[dict | None, str]:
    """date → dict(n, est, names=[[code, name, flag]]), largest company first. flag '' = announced, 'exp' = the date
    Bloomberg expects, 'est' = the same announcement a year earlier moved to a weekday."""
    from . import bbg as B
    from . import day, screen, stock
    from . import sources as S
    if S.jq_available() or not B.available():
        return None, "Earnings dates need BloombergDB."
    t = screen.table()
    key = (uni, t["built"], start, end)
    with _lock:
        if _cache.get("ek") == key:
            return _cache["ev"]
    k = {n: i for i, n in enumerate(t["keys"])}
    if "next_earn" not in k:
        return None, "Earnings dates need BloombergDB."
    asof = t["asof"]
    mem = {u["code"]: u for u in stock.universe() if day.in_uni(u, uni)}
    rows = {r[0]: r for r in t["rows"] if r[0] in mem}
    year_ago = (D.fromisoformat(asof) - dt.timedelta(days=366)).isoformat()
    try:
        ev = B._records(B.mod().get_events, None, "earnings", start=min(start, year_ago), end=asof, cols=B._EV)
    except Exception:  # noqa: BLE001  a database without the events table
        return None, "The database holds no earnings events."
    past: dict[str, set] = {}
    for e in ev:
        code, d = str(e.get("ticker") or "")[:4], B.iso(e.get("event_date"))
        if code in rows and d and d <= asof:
            past.setdefault(code, set()).add(d)
    days: dict[str, list] = {}
    for code, r in rows.items():
        cap, name = r[k["mcap"]] or 0, mem[code]["name"]
        for d in past.get(code, ()):
            if start <= d <= end:
                days.setdefault(d, []).append((cap, code, name, ""))
        proj = {B._weekday(f"{int(d[:4]) + 1}{d[4:]}") for d in past.get(code, ()) if d > year_ago and d[5:] != "02-29"}
        proj = {d for d in proj if d > asof}
        nxt = r[k["next_earn"]]
        if nxt and nxt > asof and not r[k["next_est"]]:              # Bloomberg's date replaces the estimate of the same announcement
            nd = D.fromisoformat(nxt)
            proj = {d for d in proj if abs((D.fromisoformat(d) - nd).days) > 25}
            if start <= nxt <= end:
                days.setdefault(nxt, []).append((cap, code, name, "exp"))
        for d in proj:
            if start <= d <= end:
                days.setdefault(d, []).append((cap, code, name, "est"))
    out = {d: dict(n=len(v), est=sum(1 for x in v if x[3] == "est"), names=[[c, n, f] for _, c, n, f in sorted(v, key=lambda x: -x[0])[:60]]) for d, v in days.items()}
    res = (out, f"{day.UNIS[uni]} · BloombergDB as of {asof}: announced to that day, then the date Bloomberg expects, otherwise ≈ last year's date")
    with _lock:
        _cache.update(ek=key, ev=res)
    return res


def calendar(start: str | None = None, end: str | None = None, uni: str = "t500") -> dict:
    from . import day
    if uni not in day.UNIS:
        raise ValueError("Unknown universe")
    today = D.today()
    s = D.fromisoformat(start) if start else D(today.year - (today.month <= 6), (today.month - 7) % 12 + 1, 1)
    e = D.fromisoformat(end) if end else _month_end(today.year + 1 + (today.month > 6), (today.month + 5) % 12 + 1)
    s = max(s, D(FIRST_YEAR, 1, 1))
    if e < s or (e - s).days > 1500:
        raise ValueError("The range must be up to four years, start before end")
    si, ei = s.isoformat(), e.isoformat()
    hrows, hol_basis = _holiday_rows(si, ei)
    hol = _holidays(hrows)
    us_shut = frozenset(d for ex, d, kind, _ in hrows if ex == "NYSE" and kind == "full")
    events = [x for y in range(s.year, e.year + 1) for x in _rules(y, us_shut)]
    filed = _file_rows()
    events = sorted((x for x in events + filed + hol if si <= x["date"] <= ei), key=lambda x: (x["date"], -x["imp"], x["jst"] or "99", x["title"]))
    cover: dict[str, str] = {}
    for x in filed:
        if x["series"] and x["src"] == "file":
            cover[x["series"]] = max(cover.get(x["series"], ""), x["date"])
    shut, d = {}, s
    while d <= e:
        why = closed(d)
        if why and d.weekday() < 5:
            shut[d.isoformat()] = why
        d += ONE
    try:
        earn, earn_basis = _earnings(uni, si, ei)
    except Exception as ex:  # noqa: BLE001  the calendar stands without it
        earn, earn_basis = None, f"Earnings not read: {type(ex).__name__}: {ex}"
    return dict(today=today.isoformat(), start=si, end=ei, cats=CATS, events=events, earnings=earn, closed=shut,
                coverage=[dict(series=k, last=v) for k, v in sorted(cover.items())],
                basis=dict(earnings=earn_basis, holidays=hol_basis, published=_published()[1], own=os.path.isfile(USER_FILE)))
