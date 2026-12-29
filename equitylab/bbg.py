"""BloombergDB backend. Read-only.

Used for everything when the J-Quants archive is not on the machine (the office), and by sources.py to extend the
archive's prices. Only public functions of the module are called, and only ones that are in BasketLab's data
contract (C:\\BasketLab\\docs\\DATA_CONTRACT.md, section 4), so a database that passes BasketLab's contract check
serves StockLab too:

    get_universe()  get_prices([t], adjust=True)  scan_panel(ts, "close" / "turnover")  get_series(["TPX Index"])
    get_point(ts, field)  get_fundamentals(ts)  get_estimates(ts, fperiod="1BF")  get_events(ts, "earnings" / "dividend")
    status()  config.data_root()

The module is `bloombergdb`, or the adapter named in EQUITYLAB_DB_MODULE (imported from EQUITYLAB_DB_PATH when set).
Units as in the contract: sales and net income in JPY millions per single quarter, ROE and margins and dividend
yield in percent, market cap in yen. Per-share figures are taken to be on the current split basis.
"""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import glob
import importlib
import os
import sys
import threading
from collections import Counter

from . import config
_state: dict = {}
_lock = threading.Lock()
SKIP_DIV = ("Omitted", "Cancelled", "Discontinued")


def mod():
    """The data-access module, or None when it cannot be imported (looked up once per process)."""
    if "mod" not in _state:
        with _lock:
            if "mod" not in _state:
                try:
                    if config.DB_PATH and config.DB_PATH not in sys.path:
                        sys.path.insert(0, config.DB_PATH)
                    _state["mod"] = importlib.import_module(config.DB_MODULE)
                except Exception as e:  # noqa: BLE001
                    _state["mod"], _state["error"] = None, f"{type(e).__name__}: {e}"
    return _state["mod"]


def available() -> bool:
    return mod() is not None


def error() -> str | None:
    mod()
    return _state.get("error")


def last() -> str | None:
    """Last price date held."""
    if "last" not in _state:
        try:
            _state["last"] = iso(mod().status().get("daily_latest"))
        except Exception:  # noqa: BLE001
            _state["last"] = None
    return _state["last"]


def tk(code: str) -> str:
    return f"{code} JT Equity"


def iso(v) -> str | None:
    s = str(v)[:10] if v is not None else ""
    return s if len(s) == 10 and s[4] == "-" and s[7] == "-" else None


def num(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _records(fn, *a, cols: tuple = (), **kw) -> list[dict]:
    """Call a module function and return its rows; a missing function, an error or no rows all give []."""
    try:
        df = fn(*a, **kw)
        if df is None or not len(df):
            return []
        if cols:
            df = df[[c for c in cols if c in df.columns]]
        return df.to_dict("records")
    except Exception:  # noqa: BLE001
        return []


def _point(tickers: list[str], field: str) -> dict:
    try:
        return mod().get_point(tickers, field) or {}
    except Exception:  # noqa: BLE001
        return {}


# ── reference: TSE-33 sector, size segment, Japanese name ────────────────────────────────────────────
def reference() -> dict[str, dict]:
    """code → dict(sector33 (Japanese), size, name_jp). The JPX weight file wins over the seed file shipped in ref\\."""
    if "ref" in _state:
        return _state["ref"]
    out: dict[str, dict] = {}
    for path in sorted(glob.glob(os.path.join(config.REF, "sector33_seed_*.csv")))[-1:]:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                out[r["code"].strip()] = dict(sector33=r.get("sector33", ""), size=(r.get("size") or "").replace("-", "").strip(), name_jp=r.get("name_jp", ""))
    try:
        rdir = os.path.join(mod().config.data_root(), "ref")
        for path in sorted(glob.glob(os.path.join(rdir, "topixweight_*.csv")))[-1:]:
            for enc in ("cp932", "utf-8-sig"):
                try:
                    with open(path, encoding=enc, newline="") as f:
                        rows = list(csv.reader(f))[1:]
                    break
                except UnicodeDecodeError:
                    continue
            for r in rows:
                if len(r) >= 6 and r[2].strip():
                    out.setdefault(r[2].strip(), {}).update(sector33=r[3].strip(), size=r[5].strip(), name_jp=r[1].strip())
    except Exception:  # noqa: BLE001  the seed file alone still gives sectors
        pass
    _state["ref"] = out
    return out


def universe() -> list[dict]:
    from .sources import sector_en                          # the TSE-33 translation table lives with the archive reader
    ref = reference()
    out = []
    for r in _records(mod().get_universe):
        t = str(r.get("ticker") or "")
        code = str(r.get("sec_code") or "").strip() or t.split(" ")[0]
        if not code:
            continue
        x = ref.get(code, {})
        out.append(dict(code=code, name=str(r.get("name") or code).strip(), name_jp=str(r.get("name_jp") or x.get("name_jp") or "").strip(),
                        sector=sector_en(x.get("sector33")), size=x.get("size", ""), market=str(r.get("segment") or "Other"), margin=""))
    return sorted(out, key=lambda u: u["code"])


# ── prices ───────────────────────────────────────────────────────────────────────────────────────────
def prices(code: str, start: str | None = None) -> dict:
    """Daily bars, split-adjusted to the last date held; same shape as sources.prices()."""
    rows = _records(mod().get_prices, [tk(code)], start=start, adjust=True)
    rows = sorted((r for r in rows if iso(r.get("date"))), key=lambda r: iso(r["date"]))
    d, o, h, lo, c, v, va, cf = [], [], [], [], [], [], [], []
    for r in rows:
        day = iso(r["date"])
        if d and d[-1] == day:
            continue
        cl, raw, vol = num(r.get("close")), num(r.get("unadj_close")), num(r.get("volume"))
        d.append(day)
        o.append(num(r.get("open"))); h.append(num(r.get("high"))); lo.append(num(r.get("low"))); c.append(cl)
        v.append(vol)
        t = num(r.get("turnover"))
        va.append(t if t is not None else (round(cl * vol) if cl is not None and vol is not None else None))
        cf.append(cl / raw if cl and raw else 1.0)             # the factor that was applied: adjusted over unadjusted
    return dict(d=d, o=o, h=h, l=lo, c=c, v=v, va=va, cf=cf, src="BloombergDB")


def topix() -> dict:
    rows = _records(mod().get_series, ["TPX Index"])
    return {iso(r["obs_date"]): float(r["value"]) for r in rows if iso(r.get("obs_date")) and num(r.get("value")) is not None}


def panel(codes: list[str], days: int) -> dict:
    """The last `days` rows of the close (split-adjusted) and turnover panels: dict(dates, c={code: list}, va={code: list})."""
    m = mod()
    ts = [tk(c) for c in codes]
    close = m.scan_panel(ts, "close", adjust=True).iloc[-days:]
    turn = m.scan_panel(ts, "turnover").reindex(close.index)

    def col(df, t):
        return [None if x != x else float(x) for x in df[t].tolist()] if t in df.columns else None

    c, va = {}, {}
    for code, t in zip(codes, ts):
        x = col(close, t)
        if x is not None:
            c[code] = x
            va[code] = col(turn, t) or [None] * len(x)
    return dict(dates=[iso(x) for x in close.index], c=c, va=va)


# ── financials ───────────────────────────────────────────────────────────────────────────────────────
_FD = ("ticker", "period_end", "announce_date", "sales", "eps", "ttm_eps", "net_income", "roe", "oper_margin", "bvps", "fcf")
_EV = ("ticker", "event_date", "ref_date", "subtype", "val1", "val2", "note")
_ES = ("ticker", "date", "best_eps", "best_sales", "best_tp", "best_rating", "num_eps")


def _m(x):
    return x * 1e6 if x is not None else None


def _year_back(day: str) -> str:
    y, m, d = int(day[:4]) - 1, int(day[5:7]), int(day[8:10])
    return f"{y}-{m:02d}-{min(d, calendar.monthrange(y, m)[1]):02d}"


def sym(cur, prev):
    """Change of a figure that can be negative or near zero: (cur − prev) over the mean of the two sizes."""
    if cur is None or prev is None or not (abs(cur) + abs(prev)):
        return None
    return round((cur - prev) / ((abs(cur) + abs(prev)) / 2), 4)


def _weekday(day: str) -> str:
    """Saturday → the Friday before, Sunday → the Monday after."""
    d = dt.date.fromisoformat(day)
    return (d + dt.timedelta(days={5: -1, 6: 1}.get(d.weekday(), 0))).isoformat()


def _analyst(est: list[dict], ev: list[dict], close, asof, expected=None) -> dict | None:
    """Consensus through time (weekly rows), its revisions, the target price and rating, the earnings surprises on record
    and the next announcement, which the database does not hold: it is taken to fall a year after last year's."""
    earn = sorted((dict(date=iso(e.get("event_date")), period=str(e.get("subtype") or ""), actual=num(e.get("val1")), est=num(e.get("val2")) or None,
                        time=str(e.get("note") or "")[:5]) for e in ev if iso(e.get("event_date"))), key=lambda e: e["date"])
    for e in earn:
        e["surprise"] = sym(e["actual"], e["est"]) if e["est"] is not None and e["actual"] is not None else None
    nxt = None
    if earn and asof:
        cand = sorted(x for x in (_weekday(f"{int(e['date'][:4]) + 1}{e['date'][4:]}") for e in earn[-6:] if e["date"][5:] != "02-29") if x > asof)
        if cand:
            nxt = dict(date=cand[0], basis="estimated from the date of the same announcement a year earlier")
    if expected and asof and expected > asof:                    # the date Bloomberg carries (EXPECTED_REPORT_DT) comes first
        nxt = dict(date=expected, basis="Bloomberg expected report date")
    if not est and not earn:
        return None

    def back(k, key):
        return est[-1 - k][key] if len(est) > k else None

    cur = est[-1] if est else {}
    tp = cur.get("tp")
    return dict(dates=[e["date"] for e in est], eps=[e["eps"] for e in est], tp=[e["tp"] for e in est], rating=[e["rating"] for e in est], n=[e["n"] for e in est],
                asof=cur.get("date"), eps_now=cur.get("eps"), rev4=sym(cur.get("eps"), back(4, "eps")), rev13=sym(cur.get("eps"), back(13, "eps")),
                tp_now=tp, tp_up=round(tp / close - 1, 4) if tp and close else None, tp_rev13=sym(tp, back(13, "tp")),
                rating_now=cur.get("rating"), rating_chg13=round(cur["rating"] - back(13, "rating"), 3) if cur.get("rating") is not None and back(13, "rating") is not None else None,
                n_now=cur.get("n"), surprises=earn[-8:], last_earn=earn[-1] if earn else None, next_earn=nxt)


def assemble(fd: list[dict], ev: list[dict], es: list[dict], dv: list[dict], mcap, dy_pct, close, asof, expected=None) -> dict:
    """The financials block for one name (same keys as stock._fin_build) from rows of the four frames."""
    q = {}
    for r in fd:                                                # one row per quarter, the quarter alone
        end = iso(r.get("period_end"))
        if end:
            q[end] = dict(end=end, disc=iso(r.get("announce_date")), sales=num(r.get("sales")), np=num(r.get("net_income")), eps=num(r.get("eps")),
                          ttm=num(r.get("ttm_eps")), opm=num(r.get("oper_margin")), roe=num(r.get("roe")), bps=num(r.get("bvps")), fcf=num(r.get("fcf")))
    q = [q[k] for k in sorted(q)]
    for r in q:
        r["op"] = r["sales"] * r["opm"] / 100 if r["sales"] is not None and r["opm"] is not None else None
    earn = sorted({iso(e.get("event_date")) for e in ev if iso(e.get("event_date"))})
    annual_days = {iso(e.get("event_date")) for e in ev if str(e.get("subtype") or "").endswith(":A")}
    months = Counter(int(r["end"][5:7]) for r in q if r["disc"] in annual_days)
    fm = months.most_common(1)[0][0] if months else 3           # month in which the fiscal year ends
    by_ym = {r["end"][:7]: r for r in q}

    def yoy(r, k):
        b = by_ym.get(f"{int(r['end'][:4]) - 1}{r['end'][4:7]}")
        return round(r[k] / b[k] - 1, 4) if b and r[k] is not None and b[k] and b[k] > 0 else None

    quarterly, years = [], {}
    for r in q:
        y, mo = int(r["end"][:4]), int(r["end"][5:7])
        qn = ((mo - fm - 1) % 12) // 3 + 1
        fy = y if mo <= fm else y + 1
        years.setdefault(fy, {})[qn] = r
        quarterly.append(dict(fy=f"{fy}-{fm:02d}-{calendar.monthrange(fy, fm)[1]:02d}", q=qn, end=r["end"], disc=r["disc"], sales=_m(r["sales"]), op=_m(r["op"]),
                              np=_m(r["np"]), sales_yoy=yoy(r, "sales"), op_yoy=yoy(r, "op"), np_yoy=yoy(r, "np"),
                              margin=round(r["opm"] / 100, 4) if r["opm"] is not None else None))
    divs = sorted((iso(e.get("ref_date")), num(e.get("val1"))) for e in dv
                  if iso(e.get("ref_date")) and num(e.get("val1")) is not None and str(e.get("subtype") or "") not in SKIP_DIV)

    def paid(after: str, to: str):
        x = [v for d, v in divs if after < d <= to]
        return round(sum(x), 2) if x else None

    def tot(rows, k):
        x = [r[k] for r in rows]
        return sum(x) if all(v is not None for v in x) else None

    annual = []
    for fy in sorted(years):
        rows = [years[fy].get(i) for i in (1, 2, 3, 4)]
        if any(r is None for r in rows):
            continue
        l4 = rows[3]
        eps, dps = tot(rows, "eps"), paid(_year_back(l4["end"]), l4["end"])
        annual.append(dict(fy=l4["end"], disc=l4["disc"], sales=_m(tot(rows, "sales")), op=_m(tot(rows, "op")), odp=None, np=_m(tot(rows, "np")),
                           eps=round(eps, 2) if eps is not None else None, bps=l4["bps"], ta=None, eq=None, eq_ratio=None, cfo=None, cfi=None,
                           fcf=_m(tot(rows, "fcf")), dps=dps, roe=round(l4["roe"] / 100, 4) if l4["roe"] is not None else None,
                           payout=round(dps / eps, 4) if dps is not None and eps and eps > 0 else None, sales_yoy=None, op_yoy=None))
    for a, b in zip(annual[1:], annual):
        if b["fy"][:4] == str(int(a["fy"][:4]) - 1):
            a["sales_yoy"] = round(a["sales"] / b["sales"] - 1, 4) if a["sales"] is not None and b["sales"] and b["sales"] > 0 else None
            a["op_yoy"] = round(a["op"] / b["op"] - 1, 4) if a["op"] is not None and b["op"] and b["op"] > 0 else None

    est = sorted((dict(date=iso(e.get("date")), eps=num(e.get("best_eps")), sales=num(e.get("best_sales")), tp=num(e.get("best_tp")),
                       rating=num(e.get("best_rating")), n=num(e.get("num_eps"))) for e in es if iso(e.get("date"))), key=lambda e: e["date"])
    est = [e for e in est if e["eps"] is not None]
    forecast = None
    if est:                                                      # weekly rows: 4, 13, 26 and 52 rows back are that many weeks ago
        hist = [dict(disc=est[-1 - k]["date"], doc=label, sales=_m(est[-1 - k]["sales"]), op=None, odp=None, np=None, eps=round(est[-1 - k]["eps"], 2), dps=None)
                for k, label in ((52, "52 weeks ago"), (26, "26 weeks ago"), (13, "13 weeks ago"), (4, "4 weeks ago"), (0, "latest")) if len(est) > k]
        forecast = dict(kind="consensus", fy="current fiscal year (1BF)", latest=hist[-1], history=hist, dps=None, progress=None,
                        target=est[-1]["tp"], rating=est[-1]["rating"], analysts=est[-1]["n"])
    analyst = _analyst(est, ev, close, asof, expected)
    last_q = q[-1] if q else None
    bps = next((r["bps"] for r in reversed(q) if r["bps"] is not None), None)
    val = dict(eps_f=est[-1]["eps"] if est else None, eps_a=last_q["ttm"] if last_q else None, bps=bps, dps_f=None, dps_a=None,
               dy=dy_pct / 100 if dy_pct is not None else None, dy_basis="indicated annual dividend",
               roe=round(last_q["roe"] / 100, 4) if last_q and last_q["roe"] is not None else None,
               f_basis="consensus, current fiscal year", a_basis="trailing 12 months")
    steps = dict(eps_a=[(r["disc"] or r["end"], r["ttm"]) for r in q if r["ttm"] is not None],
                 bps=[(r["disc"] or r["end"], r["bps"]) for r in q if r["bps"] is not None],
                 eps_f=[(e["date"], e["eps"]) for e in est],
                 dps=[(d, paid(_year_back(d), d)) for d, _ in divs if not asof or d <= asof])
    shares = dict(out=mcap / close, treasury=None, asof=asof) if mcap and close else None
    return dict(gaap="", annual=annual[-12:], quarterly=quarterly[-16:], forecast=forecast, shares=shares, earnings_dates=earn,
                last=max((r["disc"] for r in q if r["disc"]), default=None), val=val, source="BloombergDB", analyst=analyst, _steps=steps)


def fin(code: str, close, asof) -> dict:
    m, t = mod(), [tk(code)]
    return assemble(_records(m.get_fundamentals, t, cols=_FD), _records(m.get_events, t, "earnings", cols=_EV),
                    _records(m.get_estimates, t, fperiod="1BF", cols=_ES), _records(m.get_events, t, "dividend", cols=_EV),
                    num(_point(t, "CUR_MKT_CAP").get(t[0])), num(_point(t, "EQY_DVD_YLD_IND").get(t[0])), close, asof, iso(_point(t, "EXPECTED_REPORT_DT").get(t[0])))


def fin_all(closes: dict[str, float], asof) -> dict[str, dict]:
    """assemble() for every name in closes (code → last close), from four whole-table reads."""
    m = mod()
    ts = [tk(c) for c in closes]
    by: dict[str, list] = {}
    for i, rows in enumerate((_records(m.get_fundamentals, cols=_FD), _records(m.get_events, None, "earnings", cols=_EV),
                              _records(m.get_estimates, None, fperiod="1BF", cols=_ES), _records(m.get_events, None, "dividend", cols=_EV))):
        for r in rows:
            by.setdefault(r.get("ticker"), [[], [], [], []])[i].append(r)
    mcap, dy, exp = _point(ts, "CUR_MKT_CAP"), _point(ts, "EQY_DVD_YLD_IND"), _point(ts, "EXPECTED_REPORT_DT")
    out = {}
    for code, t in zip(closes, ts):
        f = by.get(t) or [[], [], [], []]
        out[code] = assemble(f[0], f[1], f[2], f[3], num(mcap.get(t)), num(dy.get(t)), closes[code], asof, iso(exp.get(t)))
    return out


def last_dates() -> dict:
    try:
        st = mod().status()
        return dict(prices=iso(st.get("daily_latest")), rows=st.get("daily_rows"))
    except Exception:  # noqa: BLE001
        return {}
