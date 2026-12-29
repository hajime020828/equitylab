r"""Reads the jpfactor bundle (default C:\jpfactor\out\bundle) and produces three things from the factor model.

  1. Exposure           … styles (every one in the bundle) + TSE-33 industries + market
  2. Risk decomposition … active risk (TE)² = x'Fx (factor) + Σa²σ² (stock-specific)
  3. Attribution        … excess return = Σ(active exposure × factor return) + residual

If the bundle is missing or unreadable, FM stays None (BasketLab falls back to the simple z-score display).
The location can be overridden with env EQUITYLAB_FACTOR_DIR. Uses nothing beyond pandas/numpy.
"""
from __future__ import annotations

import json
import math
import os

import numpy as np
import pandas as pd

ANN = 252.0
MIN_DAYS_OK = 500        # shown as "indicative" when the covariance was estimated on fewer days than this
FM = None
ERR = ""


def bundle_dir() -> str:
    return (os.environ.get("EQUITYLAB_FACTOR_DIR") or os.environ.get("BASKETLAB_FACTOR_DIR")) or r"C:\jpfactor\out\bundle"


class Model:
    """Arrays from the bundle, aligned to BasketLab's stock order (D.code)."""


def _code4(c, code_ix) -> str:
    c = str(c).strip().upper()
    return c[:4] if len(c) == 5 and c.endswith("0") and c[:4] in code_ix else c


# English names for the style factors of the jpfactor bundle (its meta.json labels are Japanese).
LABEL_EN = {
    "SIZE": ("Size", "ln market cap, large = +"), "NLSIZE": ("Non-linear size", "mid caps = -, size-adjusted"),
    "BETA": ("Market beta", "250d"), "RESVOL": ("Residual vol", "60d, beta/size-adjusted"),
    "LOWVOL": ("Low vol", "inverse 250d total vol, adjusted"), "MOM": ("Momentum", "12-1 month"),
    "STREV": ("Short-term reversal", "1 month contrarian"), "TURN": ("Turnover", "60d, adjusted"),
    "BP": ("Value", "B/P"), "EY": ("Forecast earnings yield", "company-forecast NP / market cap"),
    "DY": ("Forecast dividend yield", ""), "GROWTH": ("Forecast growth", "OP growth + sales growth"),
    "LEV": ("Leverage", "ln assets / equity"), "ROE": ("ROE", "latest FY NP / equity"),
    "BUYBACK": ("Buyback", "1y decrease in share count"), "YEN": ("Yen beta", "vs USDJPY change, weak yen = +"),
    "RATE": ("Rate beta", "vs JGB 10y change, rising yields = +"), "N225": ("Nikkei 225 member", "member = +, cap-weight centred"),
    "FRGN": ("Foreign ownership", "size-adjusted"), "QUALITY": ("Quality", "cash-backed earnings + OCF / assets"),
    "MARGIN": ("Margin buying", "vs shares, adjusted"), "SHORT": ("Short-sale ratio", "60d, adjusted"),
    "REV": ("Forecast revision", "3m change in NP forecast / market cap"),
}


def _split_label(lab: str, key: str):
    if key in LABEL_EN:
        return LABEL_EN[key]
    """'Size (ln market cap, large +)' → ('Size', 'ln market cap, large +')"""
    lab = lab or key
    i = lab.find("(")
    return (lab[:i].strip(), lab[i + 1:].rstrip(")").strip()) if i > 0 else (lab, "")


def load(D):
    global FM, ERR
    FM, ERR = None, ""
    try:
        FM = _load(D, bundle_dir())
    except FileNotFoundError as e:
        ERR = f"bundle not found: {e.filename or e}"
    except Exception as e:  # a broken bundle must not stop the app
        ERR = f"{type(e).__name__}: {e}"
    return FM


def _load(D, b: str) -> Model:
    with open(os.path.join(b, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    ex = pd.read_csv(os.path.join(b, "exposures_latest.csv"), dtype={"Code": str})
    cov = pd.read_csv(os.path.join(b, "factor_cov_annual.csv"), index_col=0)
    fr = pd.read_csv(os.path.join(b, "factor_returns.csv"), index_col=0)
    sr = pd.read_csv(os.path.join(b, "specific_risk.csv"), dtype={"Code": str})

    # Use only live factors (styles missing from the data source have NaN / 0 covariance)
    diag = pd.Series(np.diag(cov.reindex(index=cov.columns, columns=cov.columns).to_numpy(dtype="float64")), index=cov.columns)
    live = {k for k, v in diag.items() if np.isfinite(v) and v > 0}
    styles = [s for s in meta.get("styles", []) if s in live and s in ex.columns and s in fr.columns]
    inds = [s for s in meta.get("industries", []) if s in live and s in fr.columns]
    has_mkt = "MKT" in live and "MKT" in fr.columns
    names = (["MKT"] if has_mkt else []) + styles + inds
    if not styles:
        raise ValueError("no usable style factor in the bundle")
    m = Model()
    m.dir, m.meta = b, meta
    m.names, m.styles, m.inds = names, styles, inds
    m.S, m.I, m.K = len(styles), len(inds), len(names)
    m.o_s = 1 if has_mkt else 0                 # start of the style columns
    m.o_i = m.o_s + m.S                         # start of the industry columns
    m.group = (["mkt"] if has_mkt else []) + ["style"] * m.S + ["ind"] * m.I
    m.dead = [s for s in meta.get("styles", []) if s not in styles]
    labels = meta.get("labels", {})
    m.label = {k: _split_label(labels.get(k, k), k) for k in styles}
    F = cov.reindex(index=names, columns=names).to_numpy(dtype="float64")
    m.F = np.where(np.isfinite(F), F, 0.0)
    m.fvol = np.sqrt(np.clip(np.diag(m.F), 0, None))

    # ── Latest exposures (N×K) ──
    N = D.N
    rows = np.array([D.code_ix.get(_code4(c, D.code_ix), -1) for c in ex["Code"]])
    ok = rows >= 0
    rr = rows[ok]
    X = np.zeros((N, m.K))
    m.covered = np.zeros(N, dtype=bool)
    m.covered[rr] = True
    if has_mkt:
        X[rr, 0] = 1.0
    X[rr, m.o_s:m.o_i] = ex.loc[ok, styles].apply(pd.to_numeric, errors="coerce").fillna(0.0).to_numpy(dtype="float64")
    ipos = {k: j for j, k in enumerate(inds)}
    ind_ix = np.array([ipos.get(v, -1) for v in ex.loc[ok, "IND"]]) if "IND" in ex.columns else np.full(len(rr), -1)
    hit = ind_ix >= 0
    X[rr[hit], m.o_i + ind_ix[hit]] = 1.0
    m.X = X
    m.bx = {}                                    # cache of per-bench exposures (latest K / daily Tf×K)

    # ── Stock-specific risk (annualised variance). Stocks without an estimate use "own total variance − factor variance", floored at the median ──
    spec = np.full(N, np.nan)
    srow = np.array([D.code_ix.get(_code4(c, D.code_ix), -1) for c in sr["Code"]])
    sok = srow >= 0
    spec[srow[sok]] = pd.to_numeric(sr.loc[sok, "sigma_daily"], errors="coerce").to_numpy(dtype="float64") ** 2 * ANN
    m.has_spec = np.isfinite(spec) & (spec > 0)
    med = float(np.nanmedian(spec[m.has_spec])) if m.has_spec.any() else 0.09
    fv = np.einsum("nk,kl,nl->n", X, m.F, X)
    own = np.where(np.isfinite(D.vol60), D.vol60 ** 2 - fv, np.nan)
    m.spec = np.where(m.has_spec, spec, np.where(np.isfinite(own) & (own > med), own, med))

    # ── For attribution: daily style exposures (Tf×N×S) and factor returns (Tf×K) ──
    drow = {d: i for i, d in enumerate(D.dates)}
    fdates = [str(d)[:10] for d in fr.index]
    keep = [(i, drow[d]) for i, d in enumerate(fdates) if drow.get(d, 0) >= 1]
    m.frow = np.array([r for _, r in keep], dtype=int)          # rows in D.dates
    m.fdates = [fdates[i] for i, _ in keep]
    FR = fr.iloc[[i for i, _ in keep]].reindex(columns=names).to_numpy(dtype="float64")
    m.FR = np.where(np.isfinite(FR), FR, 0.0)
    Tf = len(keep)
    XS = np.zeros((Tf, N, m.S), dtype="float32")
    m.P = np.zeros((Tf, N), dtype="float32")
    m.M = np.zeros((N, Tf * m.S), dtype="float32")
    if Tf:
        er = pd.read_parquet(os.path.join(b, "exposures_recent.parquet"), columns=["Date", "Code"] + styles)
        tpos = {d: t for t, d in enumerate(m.fdates)}
        ti = pd.to_datetime(er["Date"]).dt.strftime("%Y-%m-%d").map(tpos)
        cmap = {c: D.code_ix.get(_code4(c, D.code_ix), -1) for c in er["Code"].unique()}
        ci = er["Code"].map(cmap)
        okr = (ti.notna() & (ci >= 0)).to_numpy()
        vals = er.loc[okr, styles].fillna(0.0).to_numpy(dtype="float32")
        XS[ti[okr].to_numpy(dtype=int), ci[okr].to_numpy(dtype=int)] = vals
        # Shape that lets the basket side be done in a single matrix product: M[n, t*S+s] = exposure × previous-day price
        # (share vector @ M = daily "holding-value-weighted exposure")
        P = np.where(np.isfinite(D.Pbt[m.frow - 1]), D.Pbt[m.frow - 1], 0.0).astype("float32")
        m.M = np.ascontiguousarray((XS * P[:, :, None]).transpose(1, 0, 2).reshape(N, Tf * m.S))
        m.P = P
    m.n_days = int(meta.get("n_days") or len(fdates))
    m.last = str(meta.get("factor_last") or (fdates[-1] if fdates else ""))[:10]
    m.first = str(meta.get("factor_first") or (fdates[0] if fdates else ""))[:10]
    m.stale = sum(1 for d in D.dates if d > m.last) if m.last else None   # lag behind the latest price date (business days)
    m.prelim = m.n_days < MIN_DAYS_OK
    return m


def _bench_x(D, BW):
    """Benchmark exposures: latest (K), and daily (Tf×K) from current weights rolled back by price to the previous day (constituents treated as fixed)."""
    m = FM
    key = getattr(BW, "cache_key", BW.id)
    hit = m.bx.get(key)
    if hit is not None:
        return hit
    xb = m.X.T @ BW.w
    Tf = len(m.frow)
    XB = np.zeros((Tf, m.K))
    if Tf:
        pT = D.Pbt[-1]
        q = np.where(pT > 0, BW.w / pT, 0.0).astype("float32")          # equivalent of "share counts"
        Wt = m.P * q[None, :]
        nrm = Wt.sum(axis=1).astype("float64")
        nrm[nrm == 0] = 1.0
        if m.o_s:
            XB[:, 0] = Wt[:, m.covered].sum(axis=1) / nrm
        XB[:, m.o_s:m.o_i] = (q @ m.M).reshape(Tf, m.S) / nrm[:, None]
        XB[:, m.o_i:] = (Wt @ m.X[:, m.o_i:].astype("float32")) / nrm[:, None]
    if len(m.bx) > 120:
        m.bx.clear()
    m.bx[key] = (xb, XB)
    return xb, XB


def info() -> dict:
    """For the on-screen footer / notes."""
    if FM is None:
        return dict(ok=False, err=ERR, dir=bundle_dir())
    m = FM
    return dict(ok=True, dir=m.dir, n_days=m.n_days, first=m.first, last=m.last, stale=m.stale, prelim=m.prelim,
                min_days=MIN_DAYS_OK, n_styles=m.S, n_inds=m.I, dead=m.dead,
                cover=int(m.covered.sum()), n_spec=int(m.has_spec.sum()), built_at=m.meta.get("built_at"))


def _sec(k: str) -> str:
    """Industry factor name (Japanese TSE-33 in the bundle) -> English, same mapping as the engine."""
    from . import engine
    return engine.sector_en(k)


def _r(x, k=4):
    x = float(x)
    return round(x, k) if math.isfinite(x) else None


def analyze(D, idx, w, nscale, shares, BW, B, start_row, g0, ex, end_row=None):
    """idx/w: basket (weights per unit of gross). BW: comparison target (benchmark with constituent weights).
    B: the selected benchmark (for an index without weights, BW is TOPIX). ex: cumulative excess (pt, length W+1)."""
    m = FM
    if m is None:
        return None
    xb_, XB_ = _bench_x(D, BW)
    aw = np.abs(w)
    # ── Exposure and risk decomposition (latest point), versus BW ──
    xp = m.X[idx].T @ w
    xa = xp - nscale * xb_
    Fx = m.F @ xa
    fc = xa * Fx                                   # active variance contribution per factor (covariances included, sums to x'Fx)
    fvar = float(fc.sum())
    a = -BW.w * nscale
    a[idx] += w
    sv = a * a * m.spec
    svar = float(sv.sum())
    tot = fvar + svar
    te = math.sqrt(tot) if tot > 0 else 0.0
    pct = (lambda v: v / tot * 100.0) if tot > 1e-9 else (lambda v: 0.0)   # TE≈0 (the benchmark itself): no breakdown
    vol_p = math.sqrt(max(0.0, float(xp @ m.F @ xp) + float((w * w * m.spec[idx]).sum())))
    g = np.array(m.group)
    grp = {k: float(fc[g == k].sum()) for k in ("mkt", "style", "ind")}
    styles = []
    for j, k in enumerate(m.styles):
        c = m.o_s + j
        nm, desc = m.label[k]
        styles.append(dict(key=k, name=nm, desc=desc, p=_r(xp[c], 3), b=_r(xb_[c], 3), a=_r(xa[c], 3),
                           fvol=_r(m.fvol[c] * 100, 2), rc=_r(pct(fc[c]), 2)))
    inds = [dict(k=_sec(k), a=_r(xa[m.o_i + j] * 100, 2), rc=_r(pct(fc[m.o_i + j]), 2)) for j, k in enumerate(m.inds)]
    top = np.argsort(-sv)[:10]
    held = set(np.asarray(idx).tolist())
    spec_top = [dict(code=D.code[i], name=D.name[i], a=_r(a[i] * 100, 2), s=_r(math.sqrt(m.spec[i]) * 100, 1), rc=_r(pct(sv[i]), 2),
                     held=bool(int(i) in held))
                for i in top if sv[i] > 0]
    out = dict(
        n_days=m.n_days, first=m.first, last=m.last, stale=m.stale, prelim=m.prelim, min_days=MIN_DAYS_OK, dead=m.dead,
        te=_r(te * 100, 2), vol=_r(vol_p * 100, 2), mkt_a=_r(xa[0], 3) if m.o_s else None,
        share=dict(factor=_r(pct(fvar), 1), spec=_r(pct(svar), 1), mkt=_r(pct(grp["mkt"]), 1),
                   style=_r(pct(grp["style"]), 1), ind=_r(pct(grp["ind"]), 1)),
        te_factor=_r(math.sqrt(max(fvar, 0.0)) * 100, 2), te_spec=_r(math.sqrt(svar) * 100, 2),
        cover=_r(float(aw[m.covered[idx]].sum() / aw.sum()) * 100, 1) if aw.sum() > 0 else None,
        cover_spec=_r(float(aw[m.has_spec[idx]].sum() / aw.sum()) * 100, 1) if aw.sum() > 0 else None,
        styles=styles, inds=inds, spec_top=spec_top, attr=None,
        # per-stock style exposures (rows follow the order of the analysis rows) for the Holdings tab's factor view
        stock={k: np.round(m.X[idx, m.o_s + j], 2).tolist() for j, k in enumerate(m.styles)},
        stock_cov=m.covered[idx].tolist(),
    )

    # ── Attribution of excess return (needs a benchmark with weights; only days that have factor returns) ──
    sel = np.nonzero((m.frow > start_row) & (m.frow <= (D.T - 1 if end_row is None else end_row)))[0]
    if not B.has_w or len(sel) < 2:
        out["attr_note"] = (f"{B.name} has no constituent weights, so return attribution is not available (pick TOPIX or a synthetic benchmark)" if not B.has_w
                            else "No factor returns are available for this period")
        return out
    rows = m.frow[sel]
    HW = D.Pbt[rows - 1][:, idx] * shares[None, :] / g0                 # holding weights as of the previous day (relative to initial gross)
    bser = B.level
    bs = nscale * bser[rows - 1] / bser[start_row]                      # benchmark-side balance (initial = nscale)
    XP = np.zeros((len(sel), m.K))
    if m.o_s:
        XP[:, 0] = HW[:, m.covered[idx]].sum(axis=1)
    sN = np.zeros(D.N, dtype="float32")
    sN[idx] = shares / g0
    XP[:, m.o_s:m.o_i] = (sN @ m.M).reshape(-1, m.S)[sel]
    XP[:, m.o_i:] = HW @ m.X[idx][:, m.o_i:]
    C = (XP - bs[:, None] * XB_[sel]) * m.FR[sel] * 100.0               # daily contribution (pt)
    j = rows - start_row                                                 # position in ex
    act = ex[j] - ex[j - 1]
    resid = act - C.sum(axis=1)
    W1 = len(ex)

    contiguous = bool(len(j) == 0 or (j[-1] - j[0] + 1 == len(j)))

    def cum(v):
        """Cumulative series on the performance window's time axis (None before the first factor-return day)."""
        s = [None] * W1
        s[j[0] - 1] = 0.0
        c = np.round(np.cumsum(v), 3).tolist()
        if contiguous:
            s[j[0]:j[-1] + 1] = c
        else:
            for q, x in zip(j.tolist(), c):
                s[q] = x
        return s

    Cm = C[:, 0] if m.o_s else np.zeros(len(sel))
    Cs, Ci = C[:, m.o_s:m.o_i].sum(axis=1), C[:, m.o_i:].sum(axis=1)
    tot_s, tot_i = C[:, m.o_s:m.o_i].sum(axis=0), C[:, m.o_i:].sum(axis=0)
    top_i = set(np.argsort(-np.abs(tot_i))[:8].tolist())          # send cumulative series only for the 8 industries with the largest contributions
    out["attr"] = dict(
        first=D.dates[rows[0] - 1], last=D.dates[rows[-1]], n=len(sel), partial=bool(rows[0] - 1 > start_row),
        total=_r(act.sum(), 3), mkt=_r(Cm.sum(), 3), style=_r(Cs.sum(), 3), ind=_r(Ci.sum(), 3), spec=_r(resid.sum(), 3),
        series=dict(total=cum(act), mkt=cum(Cm), style=cum(Cs), ind=cum(Ci), spec=cum(resid)),
        styles=[dict(key=k, name=m.label[k][0], v=_r(tot_s[q], 3), s=cum(C[:, m.o_s + q])) for q, k in enumerate(m.styles)],
        inds=[dict(k=_sec(k), v=_r(tot_i[q], 3), **({"s": cum(C[:, m.o_i + q])} if q in top_i else {})) for q, k in enumerate(m.inds)],
    )
    return out
