"""Views built on top of the analysis.

  describe(a)   one-line description of a basket ("Small-cap value, high-dividend") plus short tags, from an analysis result
  summary(a)    the few numbers a basket list needs (one row per basket)
  stock(req)    everything about one name: price against the benchmark and its sector, returns, characteristics against
                sector peers, style exposures, and the split of its moves into market / industry / style / specific

Nothing here reads the database: it uses what the engine holds in memory, plus engine.stock_extra() for the per-name
history the stock panel shows (bars, quarterly results, consensus, dividends, buybacks).
"""
from __future__ import annotations

import math

import bisect

import numpy as np

# Style tilt -> adjective for the headline. Keys are (factor key, sign). Both the factor-model keys and the simple ones.
ADJ = {
    ("BP", 1): "value", ("EY", 1): "value", ("value", 1): "value", ("ey", 1): "value",
    ("MOM", 1): "momentum", ("mom", 1): "momentum", ("MOM", -1): "contrarian", ("mom", -1): "contrarian",
    ("RESVOL", -1): "low-vol", ("LOWVOL", 1): "low-vol", ("vol", -1): "low-vol", ("RESVOL", 1): "high-vol", ("vol", 1): "high-vol",
    ("ROE", 1): "quality", ("quality", 1): "quality", ("GROWTH", 1): "growth",
}
SKIP = {"SIZE", "NLSIZE", "size", "BETA", "beta"}     # size is said in words, beta is quoted from the regression
TILT_MIN = 0.3                                         # active exposure (σ) below this is not worth a tag
WEAK = {"contrarian": 0.75}                            # low momentum is often a by-product (laggards), not a stance: needs a larger tilt


def _r(x, k=2):
    if x is None:
        return None
    x = float(x)
    return round(x, k) if math.isfinite(x) else None


def _size_word(rows) -> str:
    tot = {}
    for s, w in zip(rows["size"], rows["w"]):
        tot[s] = tot.get(s, 0.0) + abs(w or 0.0)
    g = sum(tot.values()) or 1.0
    large = (tot.get("TOPIX Core30", 0.0) + tot.get("TOPIX Large70", 0.0)) / g
    mid = tot.get("TOPIX Mid400", 0.0) / g
    small = sum(v for k, v in tot.items() if str(k).startswith("TOPIX Small")) / g
    non = max(0.0, 1.0 - large - mid - small)
    if large >= 0.6:
        return "Large-cap"
    if small >= 0.5:
        return "Small-cap"
    if mid >= 0.5:
        return "Mid-cap"
    if non >= 0.5:
        return "Non-TOPIX"
    if large + mid >= 0.8:
        return "Large/mid-cap"
    if mid + small >= 0.8:
        return "Mid/small-cap"
    return "All-cap"


def describe(a: dict) -> dict:
    """Headline and tags for an analysis result. Rules, in order:
    size word from the weight in each TOPIX size segment; one adjective from the largest style tilt that has a word
    (|active| >= 0.3σ; "contrarian" needs 0.75σ);
    "high-dividend" when the yield is 1pt or more above the benchmark; a sector name when one sector is 60% or more."""
    k = a["kpi"]
    ls = k["n_short"] > 0 and k["n_long"] > 0
    size = _size_word(a["rows"])
    src = (a.get("fm") or {}).get("styles") or a.get("factors") or []
    tilts = sorted([s for s in src if s["key"] not in SKIP and s.get("a") is not None and abs(s["a"]) >= TILT_MIN],
                   key=lambda s: -abs(s["a"]))
    adj = ""
    for s in tilts:                                    # largest tilt that has a word and is strong enough for that word
        cand = ADJ.get((s["key"], 1 if s["a"] > 0 else -1), "")
        if cand and abs(s["a"]) >= WEAK.get(cand, TILT_MIN):
            adj = cand
            break
    ch = {c["key"]: c for c in a.get("chars") or []}
    dy = ch.get("dy") or {}
    hy = dy.get("p") is not None and dy.get("b") is not None and dy["p"] - dy["b"] >= 1.0
    secs = sorted(a.get("sectors") or [], key=lambda s: -abs(s["w"] or 0.0))
    top = secs[0] if secs else None
    tags = []
    if ls:
        netp = k["net"] / k["gross"] * 100 if k["gross"] else 0.0
        head = "Long/short, " + ("dollar-neutral" if abs(netp) < 5 else f"net {netp:+.0f}%")
        tags.append(f"{k['n_long']} long / {k['n_short']} short")
        tags.append(size)
    else:
        words = [w for w in (adj, "high-dividend" if hy else "") if w]
        head = (f"{size} " + ", ".join(words)).strip()
        if k["n_long"] == 0:
            head = "Short-only · " + head
        if top and abs(top["w"] or 0) >= 60:
            head = f"{top['k']} · {head[0].lower() + head[1:]}"
        tags.append(f"{k['n']} names")
    for s in tilts[:3]:
        tags.append(f"{s['name']} {s['a']:+.1f}σ")
    for s in sorted(a.get("sectors") or [], key=lambda s: -abs(s["a"] or 0.0))[:2]:
        if abs(s["a"] or 0) >= 3:
            tags.append(f"{s['k']} {s['a']:+.0f}pt")
    legs = (a.get("scen") or {}).get("legs") or {}
    if ls and legs.get("net_beta") is not None:
        tags.append(f"net beta {legs['net_beta']:+.2f}")
    elif k.get("beta") is not None:
        b = k["beta"]
        tags.append(("low beta " if b < 0.9 else "high beta " if b > 1.1 else "beta ") + f"{b:.2f}")
    if not ls and k.get("te") is not None:
        tags.append(f"TE {k['te']:.1f}%")
    if hy:
        tags.append(f"yield {dy['p']:.1f}% vs {dy['b']:.1f}%")
    if k["n"] >= 5 and k.get("eff_n") and k["eff_n"] / k["n"] < 0.5:
        tags.append(f"concentrated (eff. N {k['eff_n']:.0f})")
    part = round((a.get("params") or {}).get("part", 0.1) * 100)
    tags.append(f"{k['days90'] if k.get('days90') is not None else '60+'}d to trade 90% at {part}% ADV")
    return dict(head=head, tags=tags, size=size)


def summary(a: dict) -> dict:
    """One row of the basket list. The request behind `a` is fixed by the caller (TOPIX, one year, 10% participation)."""
    if a.get("empty"):
        return dict(empty=True)
    k = a["kpi"]
    pr = {p["k"]: p for p in a.get("periods") or []}
    ex = a["bt"]["ex"]
    step = max(1, len(ex) // 48)
    spark = ex[::step]
    if spark[-1] != ex[-1]:
        spark = spark + [ex[-1]]
    secs = sorted(a.get("sectors") or [], key=lambda s: -abs(s["w"] or 0.0))
    ls = k["n_short"] > 0 and k["n_long"] > 0
    return dict(
        n=k["n"], ls=ls, n_long=k["n_long"], n_short=k["n_short"], gross=k["gross"], net=k["net"],
        beta=k["beta"], te=k["te"], vol=k["vol"], dy=k["dy"],
        top_sector=secs[0]["k"] if secs else None, top_w=secs[0]["w"] if secs else None,
        r1d=(pr.get("1D") or {}).get("p"), x1d=(pr.get("1D") or {}).get("a"),
        r1m=(pr.get("1M") or {}).get("p"), x1m=(pr.get("1M") or {}).get("a"),
        r1y=k["bt_ret"], x1y=k["excess"], days90=k["days90"], padv_max=k["padv_max"],
        head=a["desc"]["head"], tags=a["desc"]["tags"], size=a["desc"]["size"], spark=spark, bench=a["bench_name"],
    )


WINDOWS = [("1D", 1), ("1W", 5), ("1M", 21), ("3M", 63), ("6M", 126), ("YTD", None), ("1Y", 252)]


CLOSE_TIME = "15:30"          # TSE cash close (since 2024-11-05). An announcement at or after it moves the price the next day


def _earnings(D, i, s0, P, BL) -> list:
    """Earnings announcements of stock i inside the window that starts at row s0.
    Reaction day = the announcement day when it came out during the session, otherwise the next trading day
    (no time on record is treated as after the close). r = the stock's return that day, x = minus the benchmark's."""
    out = []
    for date, per, act, exp, tm in sorted(getattr(D, "events", {}).get(D.tickers[i], [])):
        after = not tm or tm >= CLOSE_TIME
        k = bisect.bisect_right(D.dates, date) if after else bisect.bisect_left(D.dates, date)
        if k <= s0 or k >= D.T or not (P[k - 1] > 0 and P[k] > 0):
            continue
        r = (float(P[k]) / float(P[k - 1]) - 1.0) * 100
        rb = (float(BL[k]) / float(BL[k - 1]) - 1.0) * 100 if BL[k - 1] > 0 else float("nan")
        ok = lambda v: v is not None and isinstance(v, (int, float)) and math.isfinite(v)   # noqa: E731
        out.append(dict(i=k - s0, date=date, day=D.dates[k], per=per, t=tm or None, after=bool(after),
                        act=_r(act, 2) if ok(act) else None, exp=_r(exp, 2) if ok(exp) and abs(exp) > 1e-9 else None,
                        r=_r(r, 2), x=_r(r - rb, 2)))
    return out


def _f(v):
    return v is not None and isinstance(v, (int, float)) and math.isfinite(v)


def _ohlc(D, o, s0, rl) -> dict | None:
    """Daily bars inside the window plus where the last close sits in the window's range. Prices are split-adjusted."""
    if not o:
        return None
    op, hi, lo, cl, vol = (np.asarray(o[k], dtype="float64")[s0:] for k in ("open", "high", "low", "close", "volume"))
    ok = np.isfinite(hi) & np.isfinite(lo) & np.isfinite(cl)
    if ok.sum() < 2:
        return None
    ih, il = int(np.nanargmax(np.where(ok, hi, np.nan))), int(np.nanargmin(np.where(ok, lo, np.nan)))
    last = int(np.nonzero(ok)[0][-1])
    c, h, l_ = float(cl[last]), float(hi[ih]), float(lo[il])
    vfull = np.asarray(o["volume"], dtype="float64")
    v20 = vfull[-21:-1]
    v20 = v20[np.isfinite(v20)]
    vl = float(vfull[-1]) if math.isfinite(vfull[-1]) else None
    return dict(o=rl(op, 2), h=rl(hi, 2), l=rl(lo, 2), c=rl(cl, 2), v=rl(vol, 0),
                stats=dict(close=_r(c, 1), high=_r(h, 1), high_date=D.dates[s0 + ih], low=_r(l_, 1), low_date=D.dates[s0 + il],
                           off_high=_r((c / h - 1.0) * 100, 1) if h > 0 else None, off_low=_r((c / l_ - 1.0) * 100, 1) if l_ > 0 else None,
                           pos=_r((c - l_) / (h - l_) * 100, 0) if h > l_ else None,
                           day_range=_r((float(hi[last]) / float(lo[last]) - 1.0) * 100, 2) if lo[last] > 0 else None,
                           vol=_r(vl, 0), vol_ratio=_r(vl / float(v20.mean()), 2) if vl is not None and len(v20) >= 5 and v20.mean() > 0 else None))


def _yoy(cur, base, ratio=True):
    """Change on the same quarter a year earlier. Percent for sales and profit (None when the base is not positive: a growth
    rate off a loss means nothing); a plain difference when ratio=False (margins, in points)."""
    if not (_f(cur) and _f(base)):
        return None
    if not ratio:
        return _r(cur - base, 1)
    return _r((cur / base - 1.0) * 100, 1) if base > 0 else None


def _fin(rows, n=8) -> dict | None:
    """Last n quarterly results, newest first. Money is in JPY bn (the database stores JPY millions); EPS in JPY.
    Year-on-year compares with the row whose period end is 12 months earlier (±20 days), not simply four rows back."""
    if not rows:
        return None
    import datetime as dt
    by = {}
    for r in rows:
        if r.get("per"):
            by[r["per"]] = r

    def prev(per):
        d0 = dt.date.fromisoformat(per)
        for k, r in by.items():
            if abs((d0 - dt.date.fromisoformat(k)).days - 365) <= 20:
                return r
        return None

    out = []
    for r in sorted(by.values(), key=lambda r: r["per"], reverse=True)[:n]:
        q = prev(r["per"]) or {}
        bn = lambda v: _r(v / 1e3, 1) if _f(v) else None     # noqa: E731
        out.append(dict(per=r["per"], ann=r.get("ann"), sales=bn(r.get("sales")), ni=bn(r.get("net_income")), eps=_r(r.get("eps"), 1) if _f(r.get("eps")) else None,
                        opm=_r(r.get("oper_margin"), 1) if _f(r.get("oper_margin")) else None, roe=_r(r.get("roe"), 1) if _f(r.get("roe")) else None,
                        fcf=bn(r.get("fcf")), sales_yoy=_yoy(r.get("sales"), q.get("sales")), ni_yoy=_yoy(r.get("net_income"), q.get("net_income")),
                        opm_chg=_yoy(r.get("oper_margin"), q.get("oper_margin"), ratio=False)))
    if not out:
        return None
    last = max(by.values(), key=lambda r: r["per"])
    return dict(rows=out, ttm_eps=_r(last.get("ttm_eps"), 1) if _f(last.get("ttm_eps")) else None,
                bvps=_r(last.get("bvps"), 0) if _f(last.get("bvps")) else None)


def _est(D, e, i, s0) -> dict | None:
    """Consensus for the next fiscal year blend (1BF): level now, revisions over 4 and 13 weeks, and the weekly path inside the window
    with the share price on the same dates. Revision of EPS is None when the earlier value is not positive."""
    a = (e or {}).get("1BF")
    if not a or not a.get("dates"):
        return None
    dates = a["dates"]

    def col(k):
        return a.get(k) or [None] * len(dates)

    eps, sales, tp, rating = col("best_eps"), col("best_sales"), col("best_tp"), col("best_rating")

    def last(v):
        return next((x for x in reversed(v) if _f(x)), None)

    def rev(v, weeks):
        cur = last(v)
        if cur is None or len(v) <= weeks or not _f(v[-1 - weeks]) or v[-1 - weeks] <= 0:
            return None
        return _r((cur / v[-1 - weeks] - 1.0) * 100, 1)

    px = float(D.px[i]) if math.isfinite(D.px[i]) else None
    ce, ct = last(eps), last(tp)
    b2 = (e or {}).get("2BF") or {}
    e2 = last(b2.get("best_eps") or [])
    k0 = bisect.bisect_left(dates, D.dates[s0])
    wd = dates[k0:]
    P = D.Pbt[:, i]
    pxs = []
    for d in wd:                                               # close on or before each estimate date
        k = bisect.bisect_right(D.dates, d) - 1
        pxs.append(float(P[k]) if k >= s0 and P[k] > 0 else None)

    def idx(v):
        base = next((x for x in v if _f(x) and x > 0), None)
        return [_r(x / base * 100, 2) if _f(x) and base else None for x in v]

    return dict(
        asof=dates[-1], eps=_r(ce, 1), eps2=_r(e2, 1) if e2 is not None else None,
        growth=_r((e2 / ce - 1.0) * 100, 1) if e2 is not None and ce is not None and ce > 0 else None,
        eps_4w=rev(eps, 4), eps_13w=rev(eps, 13), sales_4w=rev(sales, 4), sales_13w=rev(sales, 13), tp_4w=rev(tp, 4), tp_13w=rev(tp, 13),
        sales=_r(last(sales) / 1e3, 0) if last(sales) is not None else None,
        tp=_r(ct, 0) if ct is not None else None, upside=_r((ct / px - 1.0) * 100, 1) if ct is not None and px else None,
        pe=_r(px / ce, 1) if px and ce is not None and ce > 0 else None,
        rating=_r(last(rating), 2), n_rec=_r(last(col("num_rec")), 0), n_eps=_r(last(col("num_eps")), 0),
        dates=wd, eps_i=idx(eps[k0:]), tp_i=idx(tp[k0:]), px_i=idx(pxs)) if ce is not None or ct is not None else None


SKIP_DIV = {"Omitted", "Cancelled", "Discontinued"}


def _payout(D, x, i) -> dict | None:
    """Dividends (per share, by ex-date) and buybacks (JPY bn; the database stores JPY millions).
    A dividend row with an ex-date after the data date is a declared or forecast payment and is tagged `next`."""
    div, bb = x.get("div") or [], x.get("buyback") or []
    by = {}
    for r in div:                                              # one row per (ex-date, type): the latest announcement wins
        if r.get("ref") and _f(r.get("v")) and r["sub"] not in SKIP_DIV:
            by[(r["ref"], r["sub"])] = r
    rows = sorted(by.values(), key=lambda r: r["ref"], reverse=True)
    asof = D.asof
    yr_ago = f"{int(asof[:4]) - 1}{asof[4:]}"
    past = [r for r in rows if r["ref"] <= asof]
    ttm = sum(r["v"] for r in past if r["ref"] > yr_ago)
    fwd = [r for r in rows if r["ref"] > asof]
    px = float(D.px[i]) if math.isfinite(D.px[i]) else None
    drows = [dict(ex=r["ref"], decl=r["date"], sub=r["sub"], v=_r(r["v"], 2), next=r["ref"] > asof) for r in (fwd[-2:] + past[:6])]
    brows = [dict(date=r["date"], end=r.get("ref"), sub=r["sub"], v=_r(r["v"] / 1e3, 2)) for r in sorted(bb, key=lambda r: r["date"] or "", reverse=True)
             if _f(r.get("v")) and r["v"] > 0 and r.get("date") and r.get("note") in ("JPY", "")][:5]
    bb12 = sum(r["v"] for r in bb if _f(r.get("v")) and r.get("date") and yr_ago < r["date"] <= asof and r.get("note") in ("JPY", "")) / 1e3
    mc = float(D.mcap[i]) / 1e9 if math.isfinite(D.mcap[i]) and D.mcap[i] > 0 else None
    if not drows and not brows:
        return None
    return dict(div=drows, buyback=brows, dps_12m=_r(ttm, 2) if past else None,
                yld_12m=_r(ttm / px * 100, 2) if past and px else None, yld_ind=_r(float(D.dy[i]), 2) if math.isfinite(D.dy[i]) else None,
                next_ex=fwd[-1]["ref"] if fwd else None, bb_12m=_r(bb12, 1) if bb12 > 0 else None,
                bb_yld=_r(bb12 / mc * 100, 2) if bb12 > 0 and mc else None)


def stock(req: dict) -> dict:
    """Single-stock detail. req = the analysis request (benchmark, period) + code."""
    from . import engine
    from . import factor
    D = engine.D
    i = D.code_ix.get(engine.norm_code(req.get("code") or ""))
    if i is None:
        raise ValueError("Unknown code")
    B, BW = engine._resolve_bench(req)
    W = D.T - 1 - engine.window(req)[0]                    # same first day as the basket's window; the panel always runs to the latest day
    first = int(D.first_valid[i])
    s0 = max(D.T - 1 - W, first)
    sec = D.sector[i]
    SB = D.benches.get("sec:" + sec)                   # sector within TOPIX, built from the constituents: carries weights (style comparison)
    rl = engine._rl
    SL = engine.sector_index(sec)                      # official TOPIX-33 sector index when the database has it: the line that is drawn
    if SL is not None and not (math.isfinite(SL[s0]) and SL[s0] > 0):
        SL = None
    sec_lv = SL if SL is not None else (SB.level if SB is not None else None)
    sec_name = (f"TOPIX {sec}" if SL is not None else SB.name) if sec_lv is not None else None
    xt = engine.stock_extra(i)

    def idx100(v):
        v = np.asarray(v, dtype="float64")[s0:]
        return 100.0 * v / v[0] if v[0] > 0 else np.full(len(v), np.nan)

    Pi = D.Pbt[:, i]
    p, b = idx100(Pi), idx100(B.level)
    s = idx100(sec_lv) if sec_lv is not None else None

    def chg(v, kk):
        if kk is None or kk <= 0 or D.T <= kk or not v[-1 - kk] > 0:
            return None
        return (float(v[-1]) / float(v[-1 - kk]) - 1.0) * 100

    rets = []
    for lab, kk in WINDOWS:
        kk = D.ytd_k if kk is None else kk
        ps = chg(Pi, kk) if D.T - 1 - kk >= first else None
        bs_, ss = chg(B.level, kk), chg(sec_lv, kk) if sec_lv is not None else None
        if ps is None and bs_ is None:
            continue
        rets.append(dict(k=lab, p=_r(ps), b=_r(bs_), s=_r(ss), a=_r(ps - bs_) if ps is not None and bs_ is not None else None,
                         as_=_r(ps - ss) if ps is not None and ss is not None else None))

    # Characteristics: the stock, the median of its sector (TOPIX names when the stock is in TOPIX, else every name), and its rank there
    peers = np.array([j for j in range(D.N) if D.sector[j] == sec and (D.in_topix[j] or not D.in_topix[i])], dtype=int)
    with np.errstate(invalid="ignore", divide="ignore"):
        arr = dict(mcap=D.mcap, adv=D.adv20, beta=D.beta, vol=D.vol60 * 100, bp=np.where(D.pbr > 0, 1.0 / D.pbr, np.nan),
                   ep=np.where(D.per > 0, 100.0 / D.per, np.nan), dy=D.dy, roe=D.roe, mom=D.mom * 100, r3m=D.r3m * 100)
    spec_ = [("mcap", "Mkt cap", "jpy", 0), ("adv", "ADV (20d)", "jpy", 0), ("beta", "Beta (120d vs TOPIX)", "", 2), ("vol", "Volatility 60d", "%", 1),
             ("bp", "B/P", "", 2), ("ep", "E/P", "%", 1), ("dy", "Dividend yield", "%", 2), ("roe", "ROE", "%", 1),
             ("mom", "Momentum 12-1", "%", 0), ("r3m", "3-month return", "%", 1)]
    chars = []
    for key, name, unit, dec in spec_:
        x = arr[key]
        v = float(x[i])
        pv = x[peers]
        pv = pv[np.isfinite(pv)]
        med = float(np.median(pv)) if len(pv) else float("nan")
        pct = float((pv < v).sum() + 0.5 * (pv == v).sum()) / len(pv) * 100 if len(pv) > 1 and math.isfinite(v) else float("nan")
        chars.append(dict(key=key, name=name, unit=unit, d=dec, v=_r(v, 4 if unit != "jpy" else 0), med=_r(med, 4 if unit != "jpy" else 0), pct=_r(pct, 0)))

    order = peers[np.argsort(-np.where(np.isfinite(D.mcap[peers]), D.mcap[peers], 0.0))]
    plist = [j for j in order.tolist() if j != i][:8]
    peer_rows = [dict(code=D.code[j], name=D.name[j], mcap=_r(D.mcap[j] / 1e9, 0), r1m=_r(D.r1m[j] * 100, 1), r3m=_r(D.r3m[j] * 100, 1),
                      bp=_r(arr["bp"][j], 2), dy=_r(D.dy[j], 1), beta=_r(D.beta[j], 2)) for j in plist]

    out = dict(
        events=_earnings(D, i, s0, Pi, B.level),
        code=D.code[i], name=D.name[i], sector=sec, size=D.size[i], segment=D.segment_k[i], px=_r(D.px[i], 1), asof=D.asof,
        bench=B.name, bench_w=BW.name, bw=_r(float(BW.w[i]) * 100, 4), sector_bench=sec_name, sector_official=SL is not None,
        ohlc=_ohlc(D, xt.get("ohlc"), s0, rl), fin=_fin(xt.get("fund")), est=_est(D, xt.get("est"), i, s0), payout=_payout(D, xt, i),
        n_peers=int(len(peers)), dates=D.dates[s0:], p=rl(p, 3), b=rl(b, 3), s=rl(s, 3) if s is not None else None,
        turn=rl(D.turn[s0:, i] / 1e9, 3) if getattr(D, "turn", None) is not None else None, adv20=_r(D.adv20[i] / 1e9, 3),
        rets=rets, chars=chars, peers=peer_rows, styles=None, risk=None, decomp=None, fm_note=None,
    )

    m = factor.FM
    if m is None:
        out["fm_note"] = "Factor model not connected"
        return out
    if not m.covered[i]:
        out["fm_note"] = "Outside the factor model's universe (TOPIX): no style exposures or return split for this name"
        return out
    xs = m.X[i]
    xsec = factor._bench_x(D, SB)[0] if SB is not None and SB.has_w else None
    xbw = factor._bench_x(D, BW)[0]
    out["styles"] = [dict(key=k, name=m.label[k][0], desc=m.label[k][1], x=_r(xs[m.o_s + j]), s=_r(xsec[m.o_s + j]) if xsec is not None else None,
                          b=_r(xbw[m.o_s + j])) for j, k in enumerate(m.styles)]
    fvar = float(xs @ m.F @ xs)
    sp = float(m.spec[i])
    tot = fvar + sp
    out["risk"] = dict(total=_r(math.sqrt(max(tot, 0.0)) * 100, 1), factor=_r(math.sqrt(max(fvar, 0.0)) * 100, 1), spec=_r(math.sqrt(sp) * 100, 1),
                       spec_share=_r(sp / tot * 100, 0) if tot > 0 else None, own_spec=bool(m.has_spec[i]), prelim=m.prelim, n_days=m.n_days)

    # Return split on the days that have factor returns inside the window: r = market + industry + Σ style exposure × factor return + specific
    sel = np.nonzero(m.frow > s0)[0]
    if len(sel) >= 2:
        rows = m.frow[sel]
        r = D.R[rows - 1, i]
        r = np.where(np.isfinite(r), r, 0.0)
        Tf = len(m.frow)
        Pp = m.P[sel, i].astype("float64")
        XS = m.M[i].reshape(Tf, m.S)[sel].astype("float64") / np.where(Pp > 0, Pp, 1.0)[:, None]
        FR = m.FR[sel]
        cm = FR[:, 0] if m.o_s else np.zeros(len(sel))
        cs = XS * FR[:, m.o_s:m.o_i]
        ci = FR[:, m.o_i:] @ xs[m.o_i:]
        css = cs.sum(axis=1)
        sp_r = r - cm - css - ci
        n = len(sel)
        wins = []
        for lab, kk in [("1D", 1), ("1W", 5), ("1M", 21), ("3M", 63), ("Window", n)]:
            if kk > n or (lab != "Window" and kk == n):
                continue
            f_ = lambda v: _r(float(v[-kk:].sum()) * 100)          # noqa: E731
            wins.append(dict(k=lab, n=kk, total=f_(r), mkt=f_(cm), ind=f_(ci), style=f_(css), spec=f_(sp_r)))
        tot_s = cs.sum(axis=0) * 100
        top = np.argsort(-np.abs(tot_s))[:6]
        j = rows - s0
        L = len(p)

        def cum(v):
            s_ = [None] * L
            s_[j[0] - 1] = 0.0
            for q, x in zip(j.tolist(), np.round(np.cumsum(v) * 100, 3).tolist()):
                s_[q] = x
            return s_

        out["decomp"] = dict(first=D.dates[rows[0] - 1], last=D.dates[rows[-1]], n=n, partial=bool(rows[0] - 1 > s0), wins=wins,
                             styles=[dict(name=m.label[m.styles[q]][0], v=_r(tot_s[q])) for q in top.tolist() if abs(tot_s[q]) >= 0.005],
                             series=dict(total=cum(r), mkt=cum(cm), ind=cum(ci), style=cum(css), spec=cum(sp_r)))
    return out
