"""Basket ideas: candidate baskets built from the data already in memory, each with the reason it is on the list.

Four families:
  Theme   a fixed list of names per theme (ref\\themes.csv, editable)
  Factor  the top names of the universe on a style or a blend of styles
  Event   names picked by something that happened: an earnings reaction, estimate revisions, buybacks, a new high
  Macro   names that moved with a market driver (yen, yields, Nasdaq, oil) beyond what TOPIX explains

Evidence. A basket picked on today's data and held backwards always looks good, so that line is never offered as proof.
What is reported instead is the rule's own record: at each past formation date (every 21 business days) the rule is run
on what was known that day - past prices, results already announced, the estimates and buybacks on file - and the
return of that basket over the following 21 days is measured against TOPIX. Macro baskets get a split-sample check
(picked on the older half of the window, measured on the newer half). Themes are lists, not rules: nothing to test.

Limits that stay: the universe is today's index members with today's liquidity, and the database holds no delisted names.
"""
from __future__ import annotations

import bisect
import csv
import datetime as _dt
import math
import os
import threading
import time

import numpy as np

from .. import config
from . import engine
from . import factor
HERE = os.path.dirname(os.path.abspath(__file__))
STEP = 21                 # holding period of the record, business days
MAX_FORM = 36             # formation dates looked at, most recent first
MIN_FORM = 3              # fewer formations than this: no record is shown
ADV_MIN = 3e8             # JPY a day: floor for rule-based baskets
ADV_MIN_THEME = 1e8       # a theme keeps smaller names, but not untradable ones
SEC_CAP = 0.25            # rule-based baskets: at most this share of the names from one sector
LOOK = 250                # window of the macro sensitivities and of the look-back line
MACRO_DAYS = 5            # macro sensitivities use overlapping 5-day returns: yen, US markets and oil move after the Tokyo close,
                          # so same-day returns miss most of the link (measured: sensitivities picked on daily returns did not persist)
REACT_MIN = 0.03          # earnings reaction (excess over TOPIX on the reaction day) that counts as a beat
REACT_DAYS = 30           # how far back the earnings basket looks
CLOSE_TIME = "15:30"
UNIS = {"t500": "TOPIX500", "topix": "TOPIX"}
KINDS = ["Theme", "Factor", "Event", "Macro"]
STYLE_OF = {"value": ("BP", "value"), "ey": ("EY", "earnings yield"), "mom": ("MOM", "momentum"), "lowvol": ("LOWVOL", "low volatility"),
            "quality": ("ROE", "ROE"), "buyback": ("BUYBACK", "buyback")}
MACRO_NAMES = {
    "USDJPY Curncy": ("Weak-yen beneficiaries", "Strong-yen beneficiaries", "USD/JPY"),
    "GTJPY10Y Govt": ("Rising-yield beneficiaries", "Falling-yield beneficiaries", "the JGB 10-year yield"),
    "NDX Index": ("Moves with Nasdaq", "Moves against Nasdaq", "Nasdaq 100"),
    "CL1 Comdty": ("High-oil beneficiaries", "Low-oil beneficiaries", "WTI crude"),
}

_lock = threading.Lock()
_cache = {}               # (data key, uni, n) -> result
_pit = {"key": None, "ff": {}, "est": None, "bb": None}


def _r(x, k=2):
    if x is None:
        return None
    x = float(x)
    return round(x, k) if math.isfinite(x) else None


def _sg(x, k=1):
    return "n/a" if x is None or not math.isfinite(x) else f"{x:+.{k}f}"


def _tstat(a):
    """t-statistic of the mean (how many standard errors the average is from zero)."""
    sd = float(np.std(a, ddof=1)) if len(a) > 1 else 0.0
    return _r(float(np.mean(a)) / (sd / math.sqrt(len(a))), 1) if sd > 0 else None


def _med(x, idx):
    v = x[idx]
    v = v[np.isfinite(v)]
    return float(np.median(v)) if len(v) else float("nan")


def themes_path() -> str:
    """ref\\themes.csv next to the reference data if there is one, else the copy shipped with EquityLab."""
    try:
        p = os.path.join(engine.ref_dir(), "themes.csv")
        if os.path.isfile(p):
            return p
    except Exception:  # noqa: BLE001
        pass
    return os.path.join(config.REF, "themes.csv")


def read_themes() -> tuple:
    """-> ([(theme, note, [codes])], path). Columns: theme, code, note (the first non-empty note of a theme describes it)."""
    path = themes_path()
    out, order = {}, []
    if not os.path.isfile(path):
        return [], path
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            t, c = (row.get("theme") or "").strip(), engine.norm_code(row.get("code") or "")
            if not t or not c:
                continue
            if t not in out:
                out[t] = dict(note="", codes=[])
                order.append(t)
            if not out[t]["note"] and (row.get("note") or "").strip():
                out[t]["note"] = row["note"].strip()
            if c not in out[t]["codes"]:
                out[t]["codes"].append(c)
    return [(t, out[t]["note"], out[t]["codes"]) for t in order], path


# ───────────────────────── point-in-time inputs ─────────────────────────
def _pit_reset(D):
    if _pit["key"] != D.key:
        _pit.update(key=D.key, ff={}, est=None, bb=None)


def _ff(D, date: str):
    """Fundamentals known on `date` (announcement-gated by the database) -> dict of N-arrays, or None."""
    if date in _pit["ff"]:
        return _pit["ff"][date]
    out = None
    try:
        df = engine.db().fundamental_factors(asof=date)
        if len(df):
            df = df.drop_duplicates("ticker").set_index("ticker").reindex(D.tickers)
            out = {k: np.asarray(df[k], dtype="float64") if k in df else np.full(D.N, np.nan) for k in ("pbr", "per", "roe")}
            for k in ("pbr", "per"):
                out[k] = np.where(out[k] > 0, out[k], np.nan)
    except Exception:  # noqa: BLE001  an adapter without asof: the idea is still listed, without a record
        out = None
    _pit["ff"][date] = out
    return out


def _est(D):
    """Weekly consensus EPS (1BF) -> (dates, W x N array) or None."""
    if _pit["est"] is None:
        got = False
        try:
            e = engine.db().get_estimates(None, "1BF", ["best_eps"])
            if len(e):
                e = e.assign(d=e["date"].astype(str).str[:10])
                pv = e.pivot_table(index="d", columns="ticker", values="best_eps", aggfunc="last").sort_index().reindex(columns=D.tickers)
                got = (list(pv.index), pv.to_numpy(dtype="float64"))
        except Exception:  # noqa: BLE001
            got = False
        _pit["est"] = got
    return _pit["est"] or None


def _bb(D):
    """Open-market buybacks -> (stock index, date, JPY) arrays or None."""
    if _pit["bb"] is None:
        got = False
        try:
            d0 = D.dates[0]
            ev = engine.db().get_events(None, "buyback", start=f"{int(d0[:4]) - 1}{d0[4:]}")
            tix = {t: i for i, t in enumerate(D.tickers)}
            ii, dd, vv = [], [], []
            for t, d_, sub, v, note in zip(ev["ticker"], ev["event_date"], ev["subtype"], ev["val1"], ev["note"]):
                i = tix.get(t)
                if i is None or v is None or not (v == v) or v <= 0 or str(sub or "") != "Open Market" or str(note or "") not in ("JPY", "", "None", "nan"):
                    continue
                ii.append(i), dd.append(str(d_)[:10]), vv.append(float(v) * 1e6)
            if ii:
                got = (np.array(ii), np.array(dd), np.array(vv))
        except Exception:  # noqa: BLE001
            got = False
        _pit["bb"] = got
    return _pit["bb"] or None


# ───────────────────────── helpers ─────────────────────────
def _z(x, m):
    v = x[m & np.isfinite(x)]
    if len(v) < 30:
        return np.full(len(x), np.nan)
    lo, hi = np.percentile(v, [2, 98])
    v = np.clip(v, lo, hi)
    sd = v.std()
    return (np.clip(x, lo, hi) - v.mean()) / sd if sd > 0 else np.full(len(x), np.nan)


def _pick(score, ok, n, sectors=None, cap=0):
    s = np.where(ok & np.isfinite(score), score, -np.inf)
    out, cnt = [], {}
    for i in np.argsort(-s, kind="stable"):
        if s[i] == -np.inf or len(out) >= n:
            break
        if cap:
            k = sectors[i]
            if cnt.get(k, 0) >= cap:
                continue
            cnt[k] = cnt.get(k, 0) + 1
        out.append(int(i))
    return np.array(out, dtype=int)


def _yago(d: str) -> str:
    return f"{int(d[:4]) - 1}{d[4:]}"


def _minus(d: str, days: int) -> str:
    return (_dt.date.fromisoformat(d) - _dt.timedelta(days=days)).isoformat()


class Ctx:
    """Everything one run shares: the universe, the formation dates, the signals."""

    def __init__(self, D, uni: str, n: int):
        self.D, self.n = D, n
        self.P, self.T, self.N = D.Pbt, D.T, D.N
        self.last = D.T - 1
        self.lvl = D.bench.get("TPX Index")
        big = np.array([s in ("TOPIX Core30", "TOPIX Large70", "TOPIX Mid400") for s in D.size])
        liquid = np.isfinite(D.px) & np.isfinite(D.mcap) & (D.mcap > 0)
        with np.errstate(invalid="ignore"):
            self.uni = D.in_topix & liquid & (D.adv20 >= ADV_MIN) & (big if uni == "t500" else True)
        self.sectors = D.sector
        self.cap = max(2, math.ceil(n * SEC_CAP))
        self.skipped = []
        self.forms = [f for f in (self.last - STEP * k for k in range(1, MAX_FORM + 1)) if f >= 60][::-1]

    def ok(self, f):
        return self.uni & (self.D.first_valid <= f - 60)

    # signals: f = row of the formation date; a higher score is better; NaN = not eligible; None = cannot be computed on that date
    def s_mom(self, f):
        if f < 252:
            return None
        with np.errstate(invalid="ignore", divide="ignore"):
            s = self.P[f - 21] / self.P[f - 252] - 1.0
        return np.where(self.D.first_valid <= f - 252, s, np.nan)

    def s_lowvol(self, f):
        X = self.D.R[f - 60:f]
        m = np.isfinite(X)
        k = m.sum(axis=0)
        with np.errstate(invalid="ignore", divide="ignore"):
            mu = np.where(m, X, 0.0).sum(axis=0) / k
            sd = np.sqrt(np.where(m, (X - mu) ** 2, 0.0).sum(axis=0) / (k - 1))
        return np.where(k >= 20, -sd, np.nan)

    def s_high(self, f):
        k = min(250, f)
        if k < 120:
            return None
        with np.errstate(invalid="ignore", divide="ignore"):
            s = self.P[f] / self.P[f - k:f].max(axis=0)
        return np.where(self.D.first_valid <= f - k, s, np.nan)

    def s_rev(self, f):
        with np.errstate(invalid="ignore", divide="ignore"):
            return -(self.P[f] / self.P[f - 21] - 1.0)

    def _fund(self, f):
        D = self.D
        if f == self.last:
            return dict(pbr=D.pbr, per=D.per, roe=D.roe)
        return _ff(D, D.dates[f])

    def s_value(self, f):
        x = self._fund(f)
        with np.errstate(invalid="ignore", divide="ignore"):
            return None if x is None else 1.0 / x["pbr"]

    def s_ey(self, f):
        x = self._fund(f)
        with np.errstate(invalid="ignore", divide="ignore"):
            return None if x is None else 1.0 / x["per"]

    def s_quality(self, f):
        x = self._fund(f)
        return None if x is None else x["roe"]

    def s_dy(self, f):
        return self.D.dy if f == self.last else None          # only today's indicated yield is on file

    def s_revision(self, f):
        got = _est(self.D)
        if not got:
            return None
        ds, E = got
        d = self.D.dates[f]
        j, jp = bisect.bisect_right(ds, d) - 1, bisect.bisect_right(ds, _minus(d, 91)) - 1
        if jp < 0 or j <= jp:
            return None
        cur, prev = E[j], E[jp]
        with np.errstate(invalid="ignore", divide="ignore"):
            rev = (cur - prev) / np.maximum(np.abs(cur), np.abs(prev))
        return np.where(np.isfinite(rev) & (np.abs(rev) < 0.45), rev, np.nan)   # a jump of half the level is a split or a restatement, not a revision

    def s_buyback(self, f):
        got = _bb(self.D)
        if not got:
            return None
        ii, dd, vv = got
        d = self.D.dates[f]
        m = (dd > _yago(d)) & (dd <= d)
        amt = np.bincount(ii[m], weights=vv[m], minlength=self.N)
        with np.errstate(invalid="ignore", divide="ignore"):
            y = amt / (self.D.mcap * self.P[f] / self.P[self.last])
        return np.where(amt > 0, y, np.nan)

    def blend(self, *names):
        def sig(f):
            tot = np.zeros(self.N)
            for nm in names:
                s = getattr(self, "s_" + nm)(f)
                if s is None:
                    return None
                tot = tot + _z(np.asarray(s, dtype="float64"), self.ok(f))
            return tot
        return sig

    # the rule's record: basket formed on each past date, return over the next STEP days against TOPIX
    def track(self, sig, cap=True):
        if self.lvl is None:
            return None
        xs, ews, ds = [], [], []
        for f in self.forms:
            s = sig(f)
            if s is None:
                continue
            ok = self.ok(f)
            idx = _pick(np.asarray(s, dtype="float64"), ok, self.n, self.sectors, self.cap if cap else 0)
            if len(idx) < max(5, self.n // 3):
                continue
            g = f + STEP
            rb = self.lvl[g] / self.lvl[f] - 1.0
            xs.append(float((self.P[g, idx] / self.P[f, idx]).mean() - 1.0 - rb) * 100)
            ews.append(float((self.P[g, ok] / self.P[f, ok]).mean() - 1.0 - rb) * 100)
            ds.append(self.D.dates[f])
        if len(xs) < MIN_FORM:
            return None
        a = np.array(xs)
        return dict(kind="rule", n=len(xs), avg=_r(a.mean()), hit=_r((a > 0).mean() * 100, 0), tot=_r(a.sum(), 1), ew=_r(float(np.mean(ews))), t=_tstat(a),
                    first=ds[0], last=ds[-1], s=[_r(v, 1) for v in xs])

    # what today's names look like
    def basket(self, idx):
        D = self.D
        w = np.full(len(idx), 1.0 / len(idx))
        L = min(LOOK, D.Rfill.shape[0])
        rb = D.bench_R.get("TPX Index")
        act = (D.Rfill[-L:, idx] @ w - (rb[-L:] if rb is not None else 0.0)) * 100.0
        cum = np.cumsum(act)
        with np.errstate(invalid="ignore", divide="ignore"):
            capy = float(np.nanmin(0.10 * D.adv20[idx] / w))
        sec = {}
        for i in idx:
            sec[D.sector[i]] = sec.get(D.sector[i], 0.0) + 1.0 / len(idx)
        top = sorted(sec.items(), key=lambda kv: -kv[1])[:3]
        b = D.beta[idx]
        return dict(n=int(len(idx)), x1m=_r(act[-21:].sum()), x3m=_r(act[-63:].sum()), x6m=_r(act[-126:].sum()) if L >= 126 else None,
                    spark=[_r(v, 1) for v in cum[::4]], beta=_r(float(np.nanmean(b)) if np.isfinite(b).any() else None),
                    cap=_r(capy, 0) if math.isfinite(capy) else None, sectors=[[k, _r(v * 100, 0)] for k, v in top],
                    pos=[[D.code[i], _r(100.0 / len(idx), 4)] for i in idx], top=[[D.code[i], D.name[i]] for i in idx[:8]])


def _styles():
    """Factor-model style returns over one and three months, {key: (1M, 3M)} in %. Empty without the model."""
    m = factor.FM
    if m is None or not len(m.frow):
        return {}
    FR = m.FR * 100.0
    win = lambda v, d: _r(v[-d:].sum(), 2) if len(v) >= d else None  # noqa: E731
    return {k: (win(FR[:, m.o_s + j], 21), win(FR[:, m.o_s + j], 63)) for j, k in enumerate(m.styles)}


def _style_txt(sty, key):
    code, word = STYLE_OF.get(key, ("", ""))
    v = sty.get(code)
    if not v or v[0] is None:
        return ""
    return f" The {word} style returned {_sg(v[0])}% over one month" + (f" and {_sg(v[1])}% over three" if v[1] is not None else "") + " (factor model, other exposures held at zero)."


# ───────────────────────── the four families ─────────────────────────
def _factor_ideas(c: Ctx, sty: dict) -> list:
    D, uniname = c.D, c.uniname
    U = np.flatnonzero(c.uni)
    out = []

    def add(iid, title, sig, rule, thesis_fn, ev_fn, key=None, kind="Factor", no_record=""):
        s = sig(c.last)
        if s is None:
            return
        idx = _pick(np.asarray(s, dtype="float64"), c.ok(c.last), c.n, c.sectors, c.cap)
        if len(idx) < max(8, c.n // 2):
            return
        tr = c.track(sig)
        d = c.basket(idx)
        d.update(id=iid, kind=kind, title=title, rule=rule + f" Equal weight, at most {c.cap} names from one sector.",
                 thesis=thesis_fn(idx) + (_style_txt(sty, key) if key else ""), ev=ev_fn(idx), tr=tr,
                 tr_note="" if tr else (no_record or "Not enough history to run the rule on past dates."))
        out.append(d)

    def cmp_(x, idx, unit="", k=1):
        return f"{_med(x, idx):.{k}f}{unit} vs {_med(x, U):.{k}f}{unit}"

    add("f_value", "Value (low P/B)", c.s_value, f"The {c.n} {uniname} names with the lowest price to book.",
        lambda i: f"The cheapest names in {uniname} on book value: median P/B {_med(D.pbr, i):.2f}x against {_med(D.pbr, U):.2f}x for the universe.",
        lambda i: [["Median P/B", cmp_(D.pbr, i, "x", 2)], ["Median ROE", cmp_(D.roe, i, "%")], ["Median yield", cmp_(D.dy, i, "%")]], key="value")
    add("f_ey", "Earnings yield (low P/E)", c.s_ey, f"The {c.n} {uniname} names with the lowest price to trailing earnings (loss-makers excluded).",
        lambda i: f"The cheapest names in {uniname} on earnings: median P/E {_med(D.per, i):.1f}x against {_med(D.per, U):.1f}x for the universe.",
        lambda i: [["Median P/E", cmp_(D.per, i, "x")], ["Median ROE", cmp_(D.roe, i, "%")], ["Median P/B", cmp_(D.pbr, i, "x", 2)]], key="ey")
    add("f_dy", "High dividend yield", c.s_dy, f"The {c.n} {uniname} names with the highest indicated dividend yield.",
        lambda i: f"Income: median indicated yield {_med(D.dy, i):.1f}% against {_med(D.dy, U):.1f}% for the universe.",
        lambda i: [["Median yield", cmp_(D.dy, i, "%")], ["Median P/B", cmp_(D.pbr, i, "x", 2)], ["Median 60d vol", cmp_(D.vol60 * 100, i, "%", 0)]],
        no_record="Only today's indicated yield is on file, so the rule cannot be run on past dates.")
    add("f_mom", "Momentum (12-1 month)", c.s_mom, f"The {c.n} {uniname} names with the highest return from 12 months ago to one month ago.",
        lambda i: f"The strongest names of the past year, skipping the latest month: median 12-1 month return {_med(D.mom * 100, i):+.0f}% against {_med(D.mom * 100, U):+.0f}%.",
        lambda i: [["Median 12-1M", cmp_(D.mom * 100, i, "%", 0)], ["Median 1M", cmp_(D.r1m * 100, i, "%")], ["Median P/E", cmp_(D.per, i, "x")]], key="mom")
    add("f_lowvol", "Low volatility", c.s_lowvol, f"The {c.n} {uniname} names with the lowest 60-day volatility.",
        lambda i: f"The steadiest names in {uniname}: median 60-day volatility {_med(D.vol60 * 100, i):.0f}% against {_med(D.vol60 * 100, U):.0f}%, median beta {_med(D.beta, i):.2f}.",
        lambda i: [["Median 60d vol", cmp_(D.vol60 * 100, i, "%", 0)], ["Median beta", cmp_(D.beta, i, "", 2)], ["Median yield", cmp_(D.dy, i, "%")]], key="lowvol")
    add("f_quality", "Quality (high ROE)", c.s_quality, f"The {c.n} {uniname} names with the highest return on equity.",
        lambda i: f"The most profitable names in {uniname}: median ROE {_med(D.roe, i):.0f}% against {_med(D.roe, U):.0f}%.",
        lambda i: [["Median ROE", cmp_(D.roe, i, "%")], ["Median P/B", cmp_(D.pbr, i, "x", 2)], ["Median P/E", cmp_(D.per, i, "x")]], key="quality")
    add("f_qarp", "Quality at a reasonable price", c.blend("quality", "ey"), f"The {c.n} {uniname} names with the best sum of two scores: return on equity and earnings yield.",
        lambda i: f"Profitable and not expensive: median ROE {_med(D.roe, i):.0f}% (universe {_med(D.roe, U):.0f}%) at a median P/E of {_med(D.per, i):.1f}x (universe {_med(D.per, U):.1f}x).",
        lambda i: [["Median ROE", cmp_(D.roe, i, "%")], ["Median P/E", cmp_(D.per, i, "x")], ["Median P/B", cmp_(D.pbr, i, "x", 2)]])
    add("f_valmom", "Value with momentum", c.blend("value", "mom"), f"The {c.n} {uniname} names with the best sum of two scores: low price to book and 12-1 month return.",
        lambda i: f"Cheap names that have started to move: median P/B {_med(D.pbr, i):.2f}x (universe {_med(D.pbr, U):.2f}x) with a median 12-1 month return of {_med(D.mom * 100, i):+.0f}% (universe {_med(D.mom * 100, U):+.0f}%).",
        lambda i: [["Median P/B", cmp_(D.pbr, i, "x", 2)], ["Median 12-1M", cmp_(D.mom * 100, i, "%", 0)], ["Median ROE", cmp_(D.roe, i, "%")]])
    add("f_definc", "Defensive income", c.blend("dy", "lowvol"), f"The {c.n} {uniname} names with the best sum of two scores: indicated dividend yield and low 60-day volatility.",
        lambda i: f"Yield without the swings: median yield {_med(D.dy, i):.1f}% (universe {_med(D.dy, U):.1f}%), median 60-day volatility {_med(D.vol60 * 100, i):.0f}% (universe {_med(D.vol60 * 100, U):.0f}%).",
        lambda i: [["Median yield", cmp_(D.dy, i, "%")], ["Median 60d vol", cmp_(D.vol60 * 100, i, "%", 0)], ["Median beta", cmp_(D.beta, i, "", 2)]],
        no_record="Only today's indicated yield is on file, so the rule cannot be run on past dates.")
    add("f_rev", "One-month laggards", c.s_rev, f"The {c.n} {uniname} names with the lowest return over the last 21 business days.",
        lambda i: f"Short-term reversal: the names sold hardest over the last month, median {_med(D.r1m * 100, i):+.0f}% against {_med(D.r1m * 100, U):+.0f}% for the universe.",
        lambda i: [["Median 1M", cmp_(D.r1m * 100, i, "%")], ["Median 12-1M", cmp_(D.mom * 100, i, "%", 0)], ["Median P/B", cmp_(D.pbr, i, "x", 2)]])

    # Event family, rule-based part
    def rev_now(i):
        s = c.s_revision(c.last)
        return _med(s * 100, i), _med(s * 100, U)

    add("e_rev", "Estimate upgrades", c.s_revision, f"The {c.n} {uniname} names with the largest rise in consensus EPS (next 12 months) over 13 weeks, as a share of the level.",
        lambda i: "Analysts are raising numbers: median change in consensus EPS over 13 weeks {:+.0f}% against {:+.0f}% for the universe.".format(*rev_now(i)),
        lambda i: [["Median EPS revision", "{:+.0f}% vs {:+.0f}%".format(*rev_now(i))], ["Median P/E", cmp_(D.per, i, "x")], ["Median 3M", cmp_(D.r3m * 100, i, "%", 0)]], kind="Event")

    def bb_now(i):
        s = c.s_buyback(c.last)
        return _med(s * 100, i)

    add("e_bb", "Active repurchasers", c.s_buyback, f"The {c.n} {uniname} names that bought back the most stock on the market over 12 months, as a share of market cap.",
        lambda i: f"Companies buying their own stock: the median name repurchased {bb_now(i):.1f}% of its market cap on the market over the last 12 months.",
        lambda i: [["Median buyback / mkt cap", f"{bb_now(i):.1f}%"], ["Median P/B", cmp_(D.pbr, i, "x", 2)], ["Median yield", cmp_(D.dy, i, "%")]], key="buyback", kind="Event")
    add("e_high", "New 52-week highs", c.s_high, f"The {c.n} {uniname} names furthest above their highest close of the previous 250 days.",
        lambda i: f"Breakouts: {int((c.s_high(c.last)[i] > 1).sum())} of the {len(i)} names closed above their previous one-year high.",
        lambda i: [["Above the old high", f"{int((c.s_high(c.last)[i] > 1).sum())} of {len(i)}"], ["Median 3M", cmp_(D.r3m * 100, i, "%", 0)], ["Median P/E", cmp_(D.per, i, "x")]], kind="Event")
    return out


def _earnings_idea(c: Ctx) -> list:
    """Post-earnings drift: names that beat TOPIX by REACT_MIN or more on the day the market reacted to their results."""
    D = c.D
    if c.lvl is None or not getattr(D, "events", None):
        return []
    row = {d: i for i, d in enumerate(D.dates)}
    P, lvl, last = c.P, c.lvl, c.last
    ev = []                                              # (stock, reaction row, reaction)
    for i in np.flatnonzero(c.uni):
        for d, _per, _a, _e, tm in D.events.get(D.tickers[i], ()):
            r = row.get(d)
            if r is None:
                r = bisect.bisect_left(D.dates, d)
                tm = "00:00"                             # announced on a non-trading day: the next session reacts
            elif not tm or tm >= CLOSE_TIME:
                r += 1
            if r < 1 or r > last or D.first_valid[i] >= r:
                continue
            ev.append((int(i), r, float(P[r, i] / P[r - 1, i] - lvl[r] / lvl[r - 1])))
    done = [(i, r, x) for i, r, x in ev if x >= REACT_MIN and r + STEP <= last]
    tr = None
    if len(done) >= 20:
        fw = np.array([P[r + STEP, i] / P[r, i] - lvl[r + STEP] / lvl[r] for i, r, _ in done]) * 100
        allfw = np.array([P[r + STEP, i] / P[r, i] - lvl[r + STEP] / lvl[r] for i, r, _ in ev if r + STEP <= last]) * 100
        tr = dict(kind="event", n=len(done), avg=_r(fw.mean()), hit=_r((fw > 0).mean() * 100, 0), ew=_r(allfw.mean()), t=_tstat(fw),
                  first=D.dates[min(r for _, r, _ in done)], last=D.dates[max(r for _, r, _ in done)], s=[])
    best = {}
    for i, r, x in ev:
        if x >= REACT_MIN and r > last - REACT_DAYS and (i not in best or r > best[i][0]):
            best[i] = (r, x)
    idx = np.array([i for i, _ in sorted(best.items(), key=lambda kv: -kv[1][1])][:c.n], dtype=int)
    if len(idx) < 8:
        nrep = len({i for i, r, _ in ev if r > last - REACT_DAYS})
        c.skipped.append(f"Earnings winners: {nrep} {c.uniname} names reported in the last {REACT_DAYS} business days and {len(idx)} of them beat TOPIX by "
                         f"{REACT_MIN * 100:.0f}pt or more on the day; the basket needs 8. It comes back in the results season.")
        return []
    rx = np.array([best[i][1] for i in idx]) * 100
    d = c.basket(idx)
    d.update(id="e_pead", kind="Event", title="Earnings winners",
             rule=f"{c.uniname} names that reported in the last {REACT_DAYS} business days and beat TOPIX by {REACT_MIN * 100:.0f}pt or more on the day the market reacted "
                  f"(the same day for results before {CLOSE_TIME}, the next day otherwise). The {c.n} largest reactions, equal weight.",
             thesis=f"The market liked these results: {len(idx)} names with a median first-day gain of {np.median(rx):+.1f}pt over TOPIX. Good results tend to keep being bought for some weeks.",
             ev=[["Median first-day excess", f"{np.median(rx):+.1f}pt"], ["Reported since", D.dates[max(0, last - REACT_DAYS + 1)]], ["Names", str(len(idx))]],
             tr=tr, tr_note="" if tr else "Too few past earnings reactions in the price window to measure what followed.")
    return [d]


def _reg(Y, x, mkt):
    """Slope and t-stat of each column of Y on x, controlling for the market. Rows with a missing regressor are dropped."""
    m = np.isfinite(x) & np.isfinite(mkt)
    n = int(m.sum())
    if n < 40:
        return None, None
    x, mkt, Y = x[m], mkt[m], Y[m]
    A = np.column_stack([np.ones(n), mkt])
    xr = x - A @ np.linalg.lstsq(A, x, rcond=None)[0]
    sxx = float(xr @ xr)
    if sxx <= 0:
        return None, None
    b = xr @ Y / sxx
    Q, _ = np.linalg.qr(np.column_stack([np.ones(n), mkt, x]))
    rss = np.maximum((Y * Y).sum(axis=0) - ((Q.T @ Y) ** 2).sum(axis=0), 1e-18)
    return b, b / np.sqrt(rss / (n - 3) / sxx)


def _agg(v, k):
    """Overlapping k-day sums along the first axis (missing = no change)."""
    z = np.where(np.isfinite(v), v, 0.0)
    cs = np.concatenate([np.zeros((1,) + z.shape[1:]), np.cumsum(z, axis=0)])
    return cs[k:] - cs[:-k]


def _verdict(tr):
    """held / open / failed: what the record says about the rule. A t-statistic of 2 is the usual bar."""
    if not tr:
        return ""
    t = tr.get("t")
    if tr["kind"] == "split":
        if t is not None and t >= 2 and tr["oos"] >= 0.3 * tr["ins"]:
            return "held"
        return "open" if (t is not None and t >= 1 and tr["oos"] > 0) else "failed"
    if t is None:
        return "open"
    return "held" if t >= 2 else "failed" if t <= -2 else "open"


def _macro_ideas(c: Ctx) -> list:
    D = c.D
    mac = {m["id"]: m for m in getattr(D, "macro", [])}
    mk = mac.get("TPX Index")
    if mk is None:
        return []
    R = D.Rfill
    L = min(LOOK, R.shape[0])
    r0, r1 = R.shape[0] - L, R.shape[0]
    half = r0 + L // 2
    okv = c.uni & (D.first_valid <= r0)
    out = []
    for sid, (up, dn, word) in MACRO_NAMES.items():
        m = mac.get(sid)
        if m is None:
            continue
        x, pct = m["x"], m["unit"] == "pct"
        k = abs(m["shock"]) / 100.0 if pct else abs(m["shock"])          # the standard shock, in the regressor's units
        mag = f"{abs(m['shock']):.0f}%" if pct else f"{abs(m['shock']):.0f}bp"
        K = MACRO_DAYS
        seg = lambda a_, b_: (_agg(R[a_:b_], K), _agg(x[a_:b_], K), _agg(mk["x"][a_:b_], K))    # noqa: E731
        b, t = _reg(*seg(r0, r1))
        b1, t1 = _reg(*seg(r0, half))
        Y2, x2, m2 = seg(half, r1)
        if b is None:
            continue
        xs = x[np.isfinite(x)]
        mv = lambda d_: (float(np.prod(1 + xs[-d_:]) - 1) * 100 if pct else float(xs[-d_:].sum()))    # noqa: E731
        u = "%" if pct else "bp"
        for sgn, title in ((1, up), (-1, dn)):
            idx = _pick(sgn * t, okv, c.n)
            if len(idx) < 8:
                continue
            shock = ("+" if sgn > 0 else "-") + mag                         # the move that favours this basket
            tr, note = None, "Too little history for a split-sample check."
            if b1 is not None:                                             # picked on the older half, measured on the newer half
                i1 = _pick(sgn * t1, okv, c.n)
                bo, to = _reg(Y2[:, i1].mean(axis=1, keepdims=True), x2, m2)
                bi = float(b1[i1].mean())
                if bo is not None:
                    tr = dict(kind="split", n=int(r1 - half), ins=_r(sgn * bi * k * 100), oos=_r(sgn * float(bo[0]) * k * 100), t=_r(sgn * float(to[0]) / math.sqrt(K), 1),      # overlapping windows: about 1/K independent observations
                              first=D.dates[r0 + 1], mid=D.dates[half + 1], last=D.dates[r1], shock=shock, s=[])
                    note = ""
            imp = sgn * float(b[idx].mean()) * k * 100
            d = c.basket(idx)
            d.update(id=f"m_{sid.split(' ')[0].lower()}_{'up' if sgn > 0 else 'dn'}", kind="Macro", title=title,
                     rule=f"The {c.n} {c.uniname} names whose {K}-day return moved most reliably {'with' if sgn > 0 else 'against'} {word} over {L} days, "
                          f"after taking out the part explained by TOPIX (ranked by t-statistic). Equal weight, no sector cap.",
                     thesis=f"For a view on {word}: these names gained {_sg(imp)}% against TOPIX per {shock} in {word} over the last {L} days. "
                            f"{word[0].upper() + word[1:]} moved {_sg(mv(21), 1 if pct else 0)}{u} over one month and {_sg(mv(63), 1 if pct else 0)}{u} over three.",
                     ev=[[f"Per {shock} {m['name'].split(' (')[0]}", f"{_sg(imp)}% vs TOPIX"], ["Median t-stat", f"{np.median(sgn * t[idx]) / math.sqrt(K):.1f}"],
                         ["Driver 1M / 3M", f"{_sg(mv(21), 1 if pct else 0)}{u} / {_sg(mv(63), 1 if pct else 0)}{u}"]],
                     tr=tr, tr_note=note)
            out.append(d)
    return out


def _theme_ideas(c: Ctx) -> tuple:
    D = c.D
    themes, path = read_themes()
    out, missing = [], []
    L = min(LOOK, D.Rfill.shape[0])
    rb = D.bench_R.get("TPX Index")
    for name, note, codes in themes:
        idx, drop = [], []
        for code in codes:
            i = D.code_ix.get(code.upper())
            if i is None:
                missing.append(f"{name}: {code}")
            elif not (np.isfinite(D.px[i]) and D.adv20[i] >= ADV_MIN_THEME):
                drop.append(code)
            else:
                idx.append(i)
        if len(idx) < 4:
            continue
        idx = np.array(sorted(idx, key=lambda i: -(D.mcap[i] if np.isfinite(D.mcap[i]) else 0)), dtype=int)
        d = c.basket(idx)
        X = D.Rfill[-L:, idx] - (rb[-L:, None] if rb is not None else 0.0)
        C = np.corrcoef(X.T)
        co = float(C[np.triu_indices(len(idx), 1)].mean())
        r3 = D.Pbt[-1, idx] / D.Pbt[-64, idx] - 1.0
        b3 = (c.lvl[-1] / c.lvl[-64] - 1.0) if c.lvl is not None else 0.0
        beat = int((r3 > b3).sum())
        d.update(id="t_" + "".join(ch if ch.isalnum() else "_" for ch in name.lower())[:40], kind="Theme", title=name,
                 rule=f"{len(idx)} names listed under this theme in {os.path.basename(path)}, equal weight."
                      + (f" Left out for trading under ¥{ADV_MIN_THEME / 1e6:.0f}mn a day: {', '.join(drop)}." if drop else ""),
                 thesis=(note + ". " if note else "") + f"{beat} of {len(idx)} names beat TOPIX over three months; equal-weighted, the group is {_sg(d['x1m'])}pt against TOPIX over one month and {_sg(d['x3m'])}pt over three.",
                 ev=[["Beat TOPIX over 3M", f"{beat} of {len(idx)}"], ["Co-movement", f"{co:.2f}"], ["6M vs TOPIX", f"{_sg(d['x6m'])}pt"]],
                 tr=None, tr_note="A theme is a list of names, not a rule, so there is nothing to run on past dates. The line shows what these names did.")
        out.append(d)
    return out, missing, path


# ───────────────────────── entry point ─────────────────────────
def get(uni: str = "t500", n: int = 30) -> dict:
    """All ideas for one universe and basket size. Cached until the data changes."""
    uni = uni if uni in UNIS else "t500"
    n = int(n) if int(n) in (20, 30, 50) else 30
    D = engine.D
    key = (D.key, uni, n)
    with _lock:
        hit = _cache.get(key)
        if hit:
            return hit
        t0 = time.time()
        _pit_reset(D)
        c = Ctx(D, uni, n)
        c.uniname = UNIS[uni]
        sty = _styles()
        th, missing, path = _theme_ideas(c)
        fe = _factor_ideas(c, sty)
        ideas = th + [d for d in fe if d["kind"] == "Factor"] + _earnings_idea(c) + [d for d in fe if d["kind"] == "Event"] + _macro_ideas(c)
        for d in ideas:
            d["verdict"] = _verdict(d["tr"])
        res = dict(asof=D.asof, uni=uni, uni_name=UNIS[uni], n=n, universe_n=int(c.uni.sum()), step=STEP, kinds=KINDS,
                   forms=len(c.forms), first_form=D.dates[c.forms[0]] if c.forms else None, adv_min=ADV_MIN / 1e6,
                   themes_file=path, themes_missing=missing, skipped=c.skipped, has_model=bool(factor.FM is not None), ideas=ideas,
                   ms=round((time.time() - t0) * 1000))
        if D.key == key[0]:                                   # the data was not reloaded while this ran
            for k_ in [k_ for k_ in _cache if k_[0] != D.key]:
                del _cache[k_]
            _cache[key] = res
        return res
