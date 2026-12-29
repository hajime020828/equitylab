"""EquityLab add-ons on top of the engine: scenarios & stress, hedge ratios, rebalance trade list, weight optimizer.

Everything here is derived from the same in-memory panel as engine.analyze (daily returns of the current holdings,
held at fixed current weights). Nothing here knows about rebalancing rules or dividends.
"""
from __future__ import annotations

import math

import numpy as np

ANN = 252.0
# Macro / market drivers for the scenario table: (series id, name, unit, standard shock, lag).
# lag=1 means "previous US session": the change that Tokyo sees at the open of that day.
MACRO = [
    ("TPX Index", "TOPIX", "pct", -10.0, 0),
    ("USDJPY Curncy", "USD/JPY", "pct", -5.0, 0),
    ("GTJPY10Y Govt", "JGB 10y yield", "bp", 25.0, 0),
    ("SPX Index", "S&P 500 (prev. US session)", "pct", -5.0, 1),
    ("NDX Index", "Nasdaq 100 (prev. US session)", "pct", -5.0, 1),
    ("CL1 Comdty", "WTI crude (prev. US session)", "pct", 10.0, 1),
]
MACRO_IDS = [m[0] for m in MACRO]
HEDGES = [("TPX Index", "TOPIX futures"), ("NKY Index", "Nikkei 225 futures")]
MIN_OBS = 60


def _r(x, k=4):
    if x is None:
        return None
    x = float(x)
    return round(x, k) if math.isfinite(x) else None


def build_macro(D, raw_macro: dict):
    """Align each driver's daily change to the rows of D.R (row r = return into D.dates[r+1]). NaN where unknown."""
    out = []
    T1 = D.T - 1
    for sid, name, unit, shock, lag in MACRO:
        got = (raw_macro or {}).get(sid)
        if not got or len(got[0]) < MIN_OBS:
            continue
        ds, vs = list(got[0]), np.asarray(got[1], dtype="float64")
        with np.errstate(invalid="ignore", divide="ignore"):
            chg = (vs[1:] - vs[:-1]) * 100.0 if unit == "bp" else (vs[1:] / vs[:-1] - 1.0)   # yields are in %, so x100 = bp
        cd = ds[1:]                                   # date of each change
        pos = {d: i for i, d in enumerate(cd)}
        x = np.full(T1, np.nan)
        used = set()
        j = 0
        for r in range(T1):
            d = D.dates[r + 1]
            if lag == 0:
                i = pos.get(d)
            else:                                     # latest observation strictly before d, used once
                while j < len(cd) and cd[j] < d:
                    j += 1
                i = j - 1 if j > 0 else None
                if i is not None and (i in used or (np.datetime64(d) - np.datetime64(cd[i])).astype(int) > 5):
                    i = None
            if i is not None and np.isfinite(chg[i]):
                x[r] = chg[i]
                used.add(i)
        out.append(dict(id=sid, name=name, unit=unit, shock=shock, lag=lag, x=x))
    D.macro = out


def _beta(y, x):
    """OLS slope of y on x with its t-stat. Returns (beta, t, n)."""
    m = np.isfinite(x) & np.isfinite(y)
    n = int(m.sum())
    if n < MIN_OBS:
        return None, None, n
    xs, ys = x[m] - x[m].mean(), y[m] - y[m].mean()
    vx = float(xs @ xs)
    if vx <= 0:
        return None, None, n
    b = float(xs @ ys) / vx
    res = ys - b * xs
    se = math.sqrt(float(res @ res) / max(1, n - 2) / vx)
    return b, (b / se if se > 0 else None), n


def _beta_ex(y, x, mkt):
    """Slope of y on x controlling for the market (y ~ 1 + x + mkt)."""
    m = np.isfinite(x) & np.isfinite(y) & np.isfinite(mkt)
    if m.sum() < MIN_OBS:
        return None
    A = np.column_stack([np.ones(m.sum()), x[m], mkt[m]])
    try:
        return float(np.linalg.lstsq(A, y[m], rcond=None)[0][1])
    except np.linalg.LinAlgError:
        return None


def scenarios(D, rp, ra, rb, Rb, w, gross, L, bench_name):
    """rp: basket daily return per unit of gross (fixed current weights, last L days). ra: active (rp - bench x net).
    rb: benchmark daily return. Rb: L x n stock returns. Returns the 'scen' block of analyze()."""
    off = D.T - 1 - L                                  # row offset of the window inside D.R
    mkt = next((m["x"][-L:] for m in getattr(D, "macro", []) if m["id"] == "TPX Index"), None)
    drivers = []
    for m in getattr(D, "macro", []):
        x = m["x"][-L:]
        b, t, n = _beta(rp, x)
        if b is None:
            continue
        ba, ta, _ = _beta(ra, x)
        bx = _beta_ex(rp, x, mkt) if (mkt is not None and m["id"] != "TPX Index") else None
        k = m["shock"] / 100.0 if m["unit"] == "pct" else m["shock"]      # shock in the regressor's units
        lab = (f"{m['shock']:+.0f}%" if m["unit"] == "pct" else f"{m['shock']:+.0f}bp")
        drivers.append(dict(id=m["id"], name=m["name"], shock=lab, lag=m["lag"], n=n, t=_r(t, 1), ta=_r(ta, 1),
                            beta=_r(b if m["unit"] == "pct" else b * 100.0 * 10, 3),   # per 1% move, or % per 10bp
                            imp=_r(b * k * 100, 2), imp_jpy=_r(b * k * gross, 0),
                            act=_r(ba * k * 100, 2) if ba is not None else None,
                            imp_x=_r(bx * k * 100, 2) if bx is not None else None))

    # Worst benchmark days in the window, and what the basket did on them
    order = np.argsort(rb)[:5]
    worst = [dict(d=D.dates[off + int(j) + 1], b=_r(rb[j] * 100, 2), p=_r(rp[j] * 100, 2), a=_r(ra[j] * 100, 2)) for j in order]

    def roll(k):
        if L < k + 5:
            return None
        c = np.concatenate([[0.0], np.cumsum(rp)])
        s = c[k:] - c[:-k]
        j = int(np.argmin(s))
        return dict(k=k, v=_r(s[j] * 100, 2), d0=D.dates[off + j + 1], d1=D.dates[off + j + k])

    p5 = float(np.percentile(rp, 5))
    tail = rp[rp <= p5]
    var = dict(hist95=_r(-p5 * 100, 2), hist95_jpy=_r(-p5 * gross, 0), es95=_r(-float(tail.mean()) * 100, 2) if len(tail) else None,
               es95_jpy=_r(-float(tail.mean()) * gross, 0) if len(tail) else None,
               worst=[x for x in (roll(1), roll(5), roll(20)) if x], n=L)

    # Hedge with index futures: h = cov/var (per unit of gross). Negative notional = short the future.
    sd_p = float(rp.std(ddof=1))
    hedge = []
    for hid, hname in HEDGES:
        Bh = D.benches.get(hid)
        if Bh is None:
            continue
        rh = Bh.R[-L:]
        vh = float(rh.var(ddof=1))
        if vh <= 0:
            continue
        h = float(np.cov(rp, rh, ddof=1)[0, 1]) / vh
        res = float((rp - h * rh).std(ddof=1))
        hedge.append(dict(id=hid, name=hname, ratio=_r(h, 3), notional=_r(-h * gross, 0), vol_before=_r(sd_p * math.sqrt(ANN) * 100, 2),
                          vol_after=_r(res * math.sqrt(ANN) * 100, 2), r2=_r(1 - (res / sd_p) ** 2, 3) if sd_p > 0 else None))

    # Long / short legs (only when both exist): beta of each leg, and the short notional that makes the book beta-neutral
    legs = None
    Lm, Sm = w > 0, w < 0
    Bt = D.benches.get("TPX Index")
    if Lm.any() and Sm.any() and Bt is not None:
        rt = Bt.R[-L:]
        vt = float(rt.var(ddof=1))
        wl, ws = float(w[Lm].sum()), float(-w[Sm].sum())
        rl, rs = Rb[:, Lm] @ w[Lm] / wl, Rb[:, Sm] @ (-w[Sm]) / ws      # return of each leg per unit of its own notional
        if vt > 0:
            bl, bs = float(np.cov(rl, rt, ddof=1)[0, 1]) / vt, float(np.cov(rs, rt, ddof=1)[0, 1]) / vt
            legs = dict(beta_long=_r(bl, 3), beta_short=_r(bs, 3), vol_long=_r(float(rl.std(ddof=1)) * math.sqrt(ANN) * 100, 2),
                        vol_short=_r(float(rs.std(ddof=1)) * math.sqrt(ANN) * 100, 2), corr=_r(float(np.corrcoef(rl, rs)[0, 1]), 3),
                        long_jpy=_r(wl * gross, 0), short_jpy=_r(ws * gross, 0), net_beta=_r(wl * bl - ws * bs, 3),
                        neutral_short_jpy=_r(wl * gross * bl / bs, 0) if bs > 0.05 else None,
                        neutral_ratio=_r(bl / bs, 3) if bs > 0.05 else None)
    return dict(drivers=drivers, worst=worst, var=var, hedge=hedge, legs=legs, bench=bench_name, n=L)


# ───────────────────────── positions helper ─────────────────────────
def parse(D, norm_code, positions, unit="shares", total=1e9):
    """Same rules as engine.analyze: returns (idx, notional, unknown). Blank quantities = equal weight."""
    acc, unknown = {}, []
    for row in positions or []:
        if not row:
            continue
        code = norm_code(row[0])
        v = row[1] if len(row) > 1 else None
        try:
            v = float(str(v).replace(",", "")) if v not in (None, "") else None
        except (TypeError, ValueError):
            v = None
        i = D.code_ix.get(code)
        if i is None or not np.isfinite(D.px[i]):
            if code:
                unknown.append(code)
            continue
        if i in acc:
            acc[i] = (acc[i] or 0) + (v or 0) if (acc[i] is not None or v is not None) else None
        else:
            acc[i] = v
    if not acc:
        return np.zeros(0, dtype=int), np.zeros(0), unknown
    idx = np.fromiter(acc.keys(), dtype=int)
    val = np.array([np.nan if v is None else v for v in acc.values()], dtype="float64")
    if not np.isfinite(val).any():
        val, unit = np.ones(len(idx)), "weight"
    val = np.where(np.isfinite(val), val, 0.0)
    if unit == "shares":
        notion = val * D.px[idx]
    elif unit == "jpy":
        notion = val.copy()
    else:
        s = np.abs(val).sum()
        notion = val / s * total if s > 0 else np.zeros_like(val)
    keep = notion != 0
    return idx[keep], notion[keep], unknown


# ───────────────────────── rebalance: current → target ─────────────────────────
def trades(D, norm_code, analyze, req: dict) -> dict:
    """req = {from: {positions, unit, notional}, to: {...analyze request...}, part, lot}.
    Trade list from the current holdings to the target basket, with the same cost model as analyze()."""
    part = min(1.0, max(0.005, float(req.get("part") or 0.10)))
    kimp = float(req.get("impact_k") if req.get("impact_k") is not None else 0.7)
    lot = bool(req.get("lot"))
    f, t = req.get("from") or {}, req.get("to") or {}
    fi, fn, funk = parse(D, norm_code, f.get("positions"), f.get("unit", "shares"), float(f.get("notional") or 1e9))
    ti, tn, tunk = parse(D, norm_code, t.get("positions"), t.get("unit", "shares"), float(t.get("notional") or 1e9))
    if len(fi) == 0 and len(ti) == 0:
        return dict(empty=True)
    cur, tgt = np.zeros(D.N), np.zeros(D.N)
    cur[fi] = fn / D.px[fi]
    tgt[ti] = tn / D.px[ti]
    if lot:
        cur, tgt = np.round(cur / 100.0) * 100.0, np.round(tgt / 100.0) * 100.0
    dsh = tgt - cur
    idx = np.nonzero((cur != 0) | (tgt != 0))[0]
    px = D.px[idx]
    tr = dsh[idx] * px
    adv, spr, vol = D.adv20[idx], D.spread[idx], D.vol60[idx]
    with np.errstate(invalid="ignore", divide="ignore"):
        padv = np.abs(tr) / adv
    spr_f = np.where(np.isfinite(spr), spr, np.nanmedian(spr) if np.isfinite(spr).any() else 10.0)
    vol_f = np.where(np.isfinite(vol), vol, np.nanmedian(vol) if np.isfinite(vol).any() else 0.3)
    padv_f = np.where(np.isfinite(padv), padv, 0.0)
    cost_bps = np.where(tr != 0, spr_f / 2 + kimp * (vol_f / math.sqrt(ANN)) * np.sqrt(padv_f) * 1e4, 0.0)
    cost_jpy = np.abs(tr) * cost_bps / 1e4
    days = padv / part
    buy, sell = float(tr[tr > 0].sum()), float(-tr[tr < 0].sum())
    traded = buy + sell
    g_cur, g_tgt = float(np.abs(cur[idx] * px).sum()), float(np.abs(tgt[idx] * px).sum())
    c, g = cur[idx], tgt[idx]
    status = np.where((c == 0) & (g != 0), "New", np.where((c != 0) & (g == 0), "Exit", np.where(dsh[idx] == 0, "Hold", np.where(np.sign(c) != np.sign(g), "Flip", np.where(np.abs(g) > np.abs(c), "Add", "Reduce")))))
    order = np.argsort(-np.abs(tr))
    rows = dict(
        code=[D.code[idx[j]] for j in order], name=[D.name[idx[j]] for j in order], sector=[D.sector[idx[j]] for j in order],
        status=[str(status[j]) for j in order], side=[("BUY" if tr[j] > 0 else "SELL" if tr[j] < 0 else "") for j in order],
        cur=[_r(c[j], 0) for j in order], tgt=[_r(g[j], 0) for j in order], trade=[_r(dsh[idx[j]], 0) for j in order],
        px=[_r(px[j], 1) for j in order], notional=[_r(tr[j], 0) for j in order],
        w_cur=[_r(c[j] * px[j] / g_cur * 100, 3) if g_cur > 0 else None for j in order],
        w_tgt=[_r(g[j] * px[j] / g_tgt * 100, 3) if g_tgt > 0 else None for j in order],
        padv=[_r(padv[j] * 100, 2) for j in order], days=[_r(days[j], 2) for j in order],
        cost=[_r(cost_bps[j], 1) for j in order], cost_jpy=[_r(cost_jpy[j], 0) for j in order],
    )
    dmax = float(np.nanmax(days[tr != 0])) if (tr != 0).any() and np.isfinite(days[tr != 0]).any() else 0.0
    summ = dict(
        n_trades=int((tr != 0).sum()), n_buy=int((tr > 0).sum()), n_sell=int((tr < 0).sum()),
        n_new=int((status == "New").sum()), n_exit=int((status == "Exit").sum()), n_hold=int((status == "Hold").sum()),
        buy=_r(buy, 0), sell=_r(sell, 0), net=_r(buy - sell, 0), traded=_r(traded, 0),
        gross_cur=_r(g_cur, 0), gross_tgt=_r(g_tgt, 0),
        turnover=_r(traded / 2 / g_tgt * 100, 2) if g_tgt > 0 else None,           # one-way, % of target gross
        cost_bps=_r(float(cost_jpy.sum()) / traded * 1e4, 2) if traded > 0 else None, cost_jpy=_r(float(cost_jpy.sum()), 0),
        cost_bps_nav=_r(float(cost_jpy.sum()) / g_tgt * 1e4, 2) if g_tgt > 0 else None,
        days=int(math.ceil(dmax)) if dmax > 0 else 0, n_over=int((padv_f > part).sum()), part=part, lot=lot,
    )

    # Before / after comparison with the same benchmark, period and participation as the target request
    def side(positions, unit, notional):
        r = analyze(dict(t, positions=positions, unit=unit, notional=notional))
        if r.get("empty"):
            return None
        k, m = r["kpi"], r.get("fm")
        return dict(n=k["n"], gross=k["gross"], net=k["net"], beta=k["beta"], vol=k["vol"], te=k["te"], active_share=k["active_share"],
                    eff_n=k["eff_n"], top10=k["top10"], padv_w=k["padv_w"], days100=k["days100"], pbr=k["pbr"], per=k["per"], dy=k["dy"],
                    te_model=m["te"] if m else None, te_factor_share=m["share"]["factor"] if m else None,
                    sectors={s["k"]: s["a"] for s in r["sectors"]}, styles={s["name"]: s["a"] for s in (m["styles"] if m else r["factors"])},
                    bench=r["bench_name"])

    sh_cur = [[D.code[i], float(cur[i])] for i in idx if cur[i] != 0]
    sh_tgt = [[D.code[i], float(tgt[i])] for i in idx if tgt[i] != 0]
    a, b = (side(sh_cur, "shares", 0) if sh_cur else None), (side(sh_tgt, "shares", 0) if sh_tgt else None)
    diff = None
    if a and b:
        sec = sorted(set(a["sectors"]) | set(b["sectors"]), key=lambda k_: -abs((b["sectors"].get(k_) or 0) - (a["sectors"].get(k_) or 0)))[:8]
        sty = sorted(set(a["styles"]) | set(b["styles"]), key=lambda k_: -abs((b["styles"].get(k_) or 0) - (a["styles"].get(k_) or 0)))[:8]
        diff = dict(sectors=[dict(k=k_, a=a["sectors"].get(k_), b=b["sectors"].get(k_)) for k_ in sec],
                    styles=[dict(k=k_, a=a["styles"].get(k_), b=b["styles"].get(k_)) for k_ in sty])
    for x in (a, b):
        if x:
            x.pop("sectors", None)
            x.pop("styles", None)
    return dict(asof=D.asof, rows=rows, summary=summ, cur=a, tgt=b, diff=diff, unknown=sorted(set(funk + tunk)))


# ───────────────────────── optimizer ─────────────────────────
def _project(v, cap, target=1.0):
    """Euclidean projection onto {0 <= x <= cap, sum x = target} (bisection on the shift). cap may be a vector."""
    lo, hi = float(v.min() - target - 1.0), float(v.max())
    for _ in range(46):                                   # bracket is a few units wide: 2**-46 of it is far below 1e-12
        tau = (lo + hi) / 2
        if np.clip(v - tau, 0.0, cap).sum() > target:
            lo = tau
        else:
            hi = tau
    return np.clip(v - (lo + hi) / 2, 0.0, cap)


STYLE_PENALTY = 300.0         # style-neutral: weight of the squared active style exposures, in units of the average stock variance


def optimize(D, norm_code, req: dict, bench) -> dict:
    """Re-weight the names in the request without changing sides. Works for long-only and long-short baskets.

    Constraints (all in % of gross notional):
      - no crossover: a long stays long (w >= 0), a short stays short (w <= 0); a name may go to zero
      - each leg keeps its current size: sum of longs and sum of shorts are unchanged (so gross and net are unchanged)
      - |w_i| <= maxw                               (single-name cap, optional)
      - |w_i| x gross <= maxadv x ADV20_i           (liquidity cap, optional)
      - beta_neutral (optional): net beta = 0 for a long-short book, = 1 for a long-only basket (120d beta vs TOPIX)
      - sector_neutral (optional): for every sector held, net sector weight = net x benchmark sector weight
        (long-short, dollar-neutral: longs and shorts cancel inside each sector; long-only: benchmark sector weights,
        rescaled to the sectors the basket actually holds)
      - style_neutral (optional, needs the factor model): for every style of the model, net exposure -> net x benchmark
        exposure, i.e. no active style tilt (long-short, dollar-neutral: exposure 0). Styles listed in style_keep are
        left free, so an intended tilt can stay while the others are removed. Exact neutrality on some 15 styles at
        once is rarely possible with a few dozen names and fixed sides, so this is a heavy quadratic penalty on the
        active exposures, not an equality: the result is the closest the names allow, and what remains is reported
      - max_turnover (optional, one-way % of gross): if moving all the way to the optimum would trade more than this,
        move only part of the way along the straight line from the current weights (sides and leg sizes are preserved
        on that line; neutrality and caps are then only partly reached, and the result says so)
    The result always reports the one-way turnover from the current weights and its estimated cost
    (same model as the Liquidity tab: half spread + k x daily sigma x sqrt(traded / ADV)).
    The neutrality constraints are equalities handled by an augmented Lagrangian. When they cannot all hold
    together with the leg sizes and caps (e.g. a sector held on one side only), the result is the closest compromise
    and the remaining gap is reported in `neutral` — it is never hidden.
    objective:
      - 'min_vol': minimum variance of the book (sample covariance shrunk 20% toward its diagonal)
      - 'min_te' : minimum variance of (book - net x benchmark), benchmark at fixed current weights
    Covariance from the last `lookback` days. In-sample by construction: the reported vol / TE are measured on the
    same window the weights were fitted on. Solver: projected gradient (FISTA), each leg projected separately."""
    obj = req.get("objective") or "min_te"
    look = int(req.get("lookback") or 250)
    idx, notion, unknown = parse(D, norm_code, req.get("positions"), req.get("unit", "weight"), float(req.get("notional") or 1e9))
    if len(idx) < 2:
        raise ValueError("Need at least two valid names to optimize")
    n = len(idx)
    gross = float(np.abs(notion).sum())
    w0 = notion / gross
    sgn = np.sign(w0)
    Lm, Sm = sgn > 0, sgn < 0
    tL, tS = float(w0[Lm].sum()), float(-w0[Sm].sum())
    net = tL - tS

    # Per-name cap on |w|
    maxw = float(req.get("maxw") or 0) / 100.0
    maxadv = float(req.get("maxadv") or 0) / 100.0
    cap = np.full(n, maxw if maxw > 0 else 1.0)
    adv = D.adv20[idx]
    if maxadv > 0:
        cap = np.minimum(cap, np.where(np.isfinite(adv), maxadv * adv / gross, 0.0))
    for name, m, t in (("long", Lm, tL), ("short", Sm, tS)):
        if m.any() and float(cap[m].sum()) < t - 1e-9:
            raise ValueError(f"The caps are too tight for the {name} leg: it needs {t * 100:.1f}% of gross but the caps allow at most "
                             f"{float(cap[m].sum()) * 100:.1f}% across its {int(m.sum())} names. Raise the max weight / max %ADV, add names, or reduce the notional")

    L = min(look, D.T - 1)
    Rb = D.Rfill[-L:][:, idx]
    X = Rb - Rb.mean(axis=0)
    S = X.T @ X / (L - 1)
    rb_stat = bench.rsyn[-L:] if bench is not None and bench.rsyn is not None else None
    if obj == "min_te":
        # Exact sample tracking variance var(Xw - net*rb) = w'Sw - 2w'c + const, plus a tiny ridge for conditioning.
        # (Shrinking S here without shrinking c would bias the solution toward high-beta names.)
        if rb_stat is None:
            raise ValueError("Minimum tracking error needs a benchmark with constituent weights")
        c = net * (X.T @ (rb_stat - rb_stat.mean()) / (L - 1))
        S = S + 1e-3 * float(np.diag(S).mean()) * np.eye(n)
    else:
        # Minimum variance overfits the sample covariance, so shrink 20% toward the diagonal.
        S = 0.8 * S + 0.2 * np.diag(np.diag(S))
        c = np.zeros(n)
    # Work in x = |w| >= 0 with fixed signs: w = sgn * x, so w'Sw = x'(S * sgn sgn')x and w'c = x'(sgn * c)
    Sx, cx = S * np.outer(sgn, sgn), sgn * c
    beta_i = np.where(np.isfinite(D.beta[idx]), D.beta[idx], 1.0)

    # Neutrality constraints as rows of A x = t in x-space (w = sgn * x)
    ls = bool(Lm.any() and Sm.any())
    secs = [D.sector[i] for i in idx]
    bsec = (getattr(bench, "agg", None) or {}).get("sector", {}) if bench is not None else {}
    present = sorted(set(secs))
    tot_b = sum(bsec.get(k, 0.0) for k in present)
    sec_t = {k: (net * bsec.get(k, 0.0) / tot_b if (abs(net) > 1e-9 and tot_b > 0) else 0.0) for k in present}
    beta_t = 0.0 if ls else 1.0
    rows_a, t_a = [], []
    if req.get("beta_neutral"):
        rows_a.append(beta_i * sgn)
        t_a.append(beta_t)
    if req.get("sector_neutral"):
        for k in present:
            rows_a.append(np.array([1.0 if q == k else 0.0 for q in secs]) * sgn)
            t_a.append(sec_t[k])
    # Style exposures of the factor model (active = w'X - net x benchmark exposure)
    from . import factor
    fm = factor.FM
    sty = None
    if fm is not None and bench is not None and getattr(bench, "w", None) is not None and fm.S:
        xb_ = factor._bench_x(D, bench)[0]
        Xs = np.asarray(fm.X[idx][:, fm.o_s:fm.o_i], dtype="float64")
        keep = set(req.get("style_keep") or [])
        sty = dict(X=Xs, t=net * np.asarray(xb_[fm.o_s:fm.o_i], dtype="float64"), keys=list(fm.styles), free=[k in keep for k in fm.styles])
    pen = bool(req.get("style_neutral"))
    if pen:
        if sty is None:
            raise ValueError("Style-neutral needs the factor model and a benchmark with constituent weights")
        cj = [j for j in range(len(sty["keys"])) if not sty["free"][j]]
        As = (sty["X"][:, cj] * sgn[:, None]).T                    # active exposure of the constrained styles = As x - ts
        ts = sty["t"][cj]
        rho_s = STYLE_PENALTY * float(np.diag(S).mean())           # a 0.1σ tilt costs about as much as the whole variance of a diversified book
        Sx = Sx + rho_s * (As.T @ As)
        cx = cx + rho_s * (As.T @ ts)
    A, tvec = (np.array(rows_a), np.array(t_a)) if rows_a else (np.zeros((0, n)), np.zeros(0))

    def style_act(w):
        return sty["X"].T @ w - sty["t"]

    def sector_gap(w):
        """Largest |net sector weight - target| over the sectors held, in pt, and which sector."""
        worst, name = 0.0, ""
        for k in present:
            g_ = sum(w[j] for j in range(n) if secs[j] == k) - sec_t[k]
            if abs(g_) > abs(worst):
                worst, name = g_, k
        return worst * 100, name

    def proj(v):
        out = np.zeros(n)
        if Lm.any():
            out[Lm] = _project(v[Lm], cap[Lm], tL)
        if Sm.any():
            out[Sm] = _project(v[Sm], cap[Sm], tS)
        return out

    def st(w):
        r = Rb @ w
        aw = np.abs(w)
        with np.errstate(invalid="ignore", divide="ignore"):
            padv = aw * gross / adv
        return dict(vol=_r(float(r.std(ddof=1)) * math.sqrt(ANN) * 100, 2),
                    te=_r(float((r - net * rb_stat).std(ddof=1)) * math.sqrt(ANN) * 100, 2) if rb_stat is not None else None,
                    net_beta=_r(float(w @ beta_i), 3), sector_gap=_r(sector_gap(w)[0], 2), sector_gap_name=sector_gap(w)[1], eff_n=_r(float(aw.sum()) ** 2 / float((aw ** 2).sum()), 1),
                    max_w=_r(float(aw.max()) * 100, 2), max_padv=_r(float(np.nanmax(padv)) * 100, 1) if np.isfinite(padv).any() else None,
                    n=int((aw > 1e-6).sum()), n_long=int((w > 1e-6).sum()), n_short=int((w < -1e-6).sum()))

    # FISTA on f(x) = x'Sx x - 2 x'cx with projection; Lipschitz constant from a few power iterations
    v = np.ones(n) / math.sqrt(n)
    for _ in range(30):
        v = Sx @ v
        v /= np.linalg.norm(v) or 1.0
    lip_s = 2.0 * abs(float(v @ Sx @ v)) * 1.05 or 1.0
    m_a = len(tvec)
    if m_a:                                              # augmented Lagrangian: penalty curvature 10x the risk curvature
        lam_a = float(np.linalg.eigvalsh(A @ A.T).max()) or 1.0
        rho = 10.0 * lip_s / lam_a
        lip = lip_s + rho * lam_a
    else:
        rho, lip = 0.0, lip_s
    mu = np.zeros(m_a)
    x = proj(np.abs(w0))
    res_hist = []
    for _outer in range(40 if m_a else 1):
        y, tk = x.copy(), 1.0
        for _ in range(int(req.get("iters") or ((1000 if pen else 400) if m_a else (10000 if pen else 3000)))):   # the penalty slows convergence
            g = 2.0 * (Sx @ y - cx)
            if m_a:
                g = g + A.T @ (mu + rho * (A @ y - tvec))
            xn = proj(y - g / lip)
            tn = (1 + math.sqrt(1 + 4 * tk * tk)) / 2
            y = xn + (tk - 1) / tn * (xn - x)
            if np.abs(xn - x).max() < (1e-10 if pen else 1e-7):   # weights are reported to 1e-6 (the penalty makes steps tiny: tighter test)
                x = xn
                break
            x, tk = xn, tn
        if not m_a:
            break
        res = A @ x - tvec
        rmax = float(np.abs(res).max())
        if rmax < 2e-5:
            break
        res_hist.append(rmax)
        if len(res_hist) >= 6 and rmax > 0.98 * res_hist[-4]:   # no longer closing the gap: the constraints cannot all hold
            break
        mu = mu + rho * res
    x = np.where(x < 1e-6, 0.0, x)
    for m, t in ((Lm, tL), (Sm, tS)):                    # restore the exact leg sizes after zeroing dust
        if m.any() and x[m].sum() > 0:
            x[m] = np.minimum(x[m] * t / x[m].sum(), np.maximum(cap[m], x[m]))
    w = sgn * x
    # Turnover from the current weights; with a limit, stop part of the way to the optimum
    w_opt = w.copy()
    to_full = float(np.abs(w_opt - w0).sum()) / 2.0
    max_to = float(req.get("max_turnover") or 0) / 100.0
    theta = 1.0
    if max_to > 0 and to_full > max_to:
        theta = max_to / to_full
        w = w0 + theta * (w_opt - w0)
        x = np.abs(w)
    dw = np.abs(w - w0) * gross                          # traded notional per name
    spr, vol_i = D.spread[idx], D.vol60[idx]
    spr_f = np.where(np.isfinite(spr), spr, np.nanmedian(spr) if np.isfinite(spr).any() else 10.0)
    vol_f = np.where(np.isfinite(vol_i), vol_i, np.nanmedian(vol_i) if np.isfinite(vol_i).any() else 0.3)
    with np.errstate(invalid="ignore", divide="ignore"):
        tp = np.where(np.isfinite(adv) & (adv > 0), dw / adv, 0.0)
    kimp = float(req.get("impact_k") if req.get("impact_k") is not None else 0.7)
    cost_i = np.where(dw > 0, spr_f / 2 + kimp * (vol_f / math.sqrt(ANN)) * np.sqrt(tp) * 1e4, 0.0) * dw / 1e4
    traded = float(dw.sum())
    trade = dict(turnover=_r(traded / 2 / gross * 100, 2), turnover_full=_r(to_full * 100, 2), theta=_r(theta, 3), limited=bool(theta < 1.0),
                 max_turnover=_r(max_to * 100, 2) if max_to > 0 else None, traded=_r(traded, 0), cost_jpy=_r(float(cost_i.sum()), 0),
                 cost_bps=_r(float(cost_i.sum()) / traded * 1e4, 2) if traded > 0 else None, cost_bps_gross=_r(float(cost_i.sum()) / gross * 1e4, 2),
                 max_trade_padv=_r(float(tp.max()) * 100, 1) if len(tp) else None, n_trades=int((dw > 1e-9 * gross).sum()))
    order = np.argsort(-np.abs(w))
    neutral = None
    if m_a or pen:
        gap, gname = sector_gap(w)
        nb = float(w @ beta_i)
        neutral = dict(
            beta=dict(target=beta_t, achieved=_r(nb, 3), ok=bool(abs(nb - beta_t) < 0.01)) if req.get("beta_neutral") else None,
            sector=dict(max_gap=_r(gap, 2), name=gname, ok=bool(abs(gap) < 0.05), n_sectors=len(present)) if req.get("sector_neutral") else None,
            style=None)
        if req.get("style_neutral"):
            sa = style_act(w)
            cons = [j for j in range(len(sa)) if not sty["free"][j]]
            jw = max(cons, key=lambda j: abs(sa[j])) if cons else None
            neutral["style"] = dict(max_gap=_r(sa[jw], 3) if jw is not None else 0.0, name=fm.label[sty["keys"][jw]][0] if jw is not None else "",
                                    ok=bool(jw is None or abs(sa[jw]) < 0.05), n=len(cons))
    styles = None
    if sty is not None:
        b_, a_ = style_act(w0), style_act(w)
        styles = [dict(key=k, name=fm.label[k][0], b=_r(b_[j], 3), a=_r(a_[j], 3), free=bool(sty["free"][j]), con=bool(req.get("style_neutral") and not sty["free"][j]))
                  for j, k in enumerate(sty["keys"])]
    return dict(neutral=neutral, styles=styles, trade=trade, objective=obj, bench=bench.name if bench is not None else None, lookback=L, long_short=bool(Sm.any() and Lm.any()),
                maxw=_r(maxw * 100, 2) if maxw > 0 else None, maxadv=_r(maxadv * 100, 2) if maxadv > 0 else None,
                gross=_r(gross, 0), long_pct=_r(tL * 100, 2), short_pct=_r(tS * 100, 2), unknown=unknown,
                before=st(w0), after=st(w), dropped=int((x == 0).sum()), n_at_cap=int((x >= cap - 1e-6).sum()),
                weights=[[D.code[idx[j]], _r(w[j] * 100, 4)] for j in order if x[j] > 0])
