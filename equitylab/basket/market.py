"""Views that are not about one basket: how each factor has paid lately, and how the stored baskets relate to each other.

factors()  -> return of every factor of the model over 1D / 1W / 1M / 3M and the whole estimation window
baskets()  -> correlation of the baskets' active returns, weight overlap, and each basket's recent active return
Both are read-only summaries of what the engine and the factor model already hold in memory."""
import math

import numpy as np

from . import engine
from . import extras
from . import factor
ANN = 252
WIN = (("d1", 1), ("w1", 5), ("m1", 21), ("m3", 63))
LOOK = 250


def _r(x, k=2):
    x = float(x)
    return round(x, k) if math.isfinite(x) else None


def factors():
    """Factor returns in % (a style's return is that of a portfolio with +1σ exposure to it and none to the others)."""
    m, D = factor.FM, engine.D
    if m is None or not len(m.frow):
        return None
    FR = m.FR * 100.0
    n = FR.shape[0]

    def item(c, key, name, desc):
        v = FR[:, c]
        out = dict(key=key, name=name, desc=desc, all=_r(v.sum()), vol=_r(v.std(ddof=1) * math.sqrt(ANN), 1) if n > 2 else None,
                   s=np.round(np.cumsum(v), 2).tolist())
        for k, d in WIN:
            out[k] = _r(v[-d:].sum()) if n >= d else None
        return out

    styles = [item(m.o_s + j, k, m.label[k][0], m.label[k][1]) for j, k in enumerate(m.styles)]
    inds = [item(m.o_i + j, k, factor._sec(k), "Industry") for j, k in enumerate(m.inds)]
    mkt = item(0, "MKT", "Market", "the market factor") if m.o_s else None
    return dict(first=D.dates[m.frow[0]], last=D.dates[m.frow[-1]], n=int(n), dates=[D.dates[r] for r in m.frow],
                prelim=bool(m.prelim), styles=styles, inds=inds, mkt=mkt)


def baskets(items: list) -> dict:
    """items: [{id, name, src, unit, positions, notional}] as stored. Active return = basket return on gross minus
    net exposure x TOPIX (for a dollar-neutral long-short book that is simply its own return)."""
    D = engine.D
    BW = D.benches.get("TPX Index")
    L = min(LOOK, D.Rfill.shape[0])
    rb = BW.rsyn[-L:] if BW is not None and BW.rsyn is not None else np.zeros(L)
    rows, W, R = [], [], []
    for b in items:
        try:
            idx, notion, _ = extras.parse(D, engine.norm_code, b["positions"], b.get("unit", "weight"), float(b.get("notional") or 1e9))
        except Exception:  # noqa: BLE001
            continue
        g = float(np.abs(notion).sum())
        if not len(idx) or g <= 0:
            continue
        w = np.zeros(D.N)
        w[idx] = notion / g
        net = float(w.sum())
        act = (D.Rfill[-L:] @ w - net * rb) * 100.0
        rows.append(dict(id=b["id"], name=b["name"], src=b.get("src"), n=int(len(idx)), ls=bool((w < 0).any() and (w > 0).any()), net=_r(net * 100, 0),
                         te=_r(act.std(ddof=1) * math.sqrt(ANN), 1), **{k: _r(act[-d:].sum()) for k, d in WIN}))
        W.append(w)
        R.append(act)
    nb = len(rows)
    if nb < 2:
        return dict(rows=rows, corr=None, overlap=None, look=L)
    R, W = np.array(R), np.array(W)
    sd = R.std(axis=1, ddof=1)
    sd[sd == 0] = np.nan
    X = (R - R.mean(axis=1, keepdims=True)) / sd[:, None]
    C = X @ X.T / (L - 1)
    ov = np.zeros((nb, nb))
    for i in range(nb):
        same = np.sign(W) == np.sign(W[i])[None, :]
        ov[i] = (np.minimum(np.abs(W), np.abs(W[i])[None, :]) * same).sum(axis=1) * 100
    for i, r in enumerate(rows):                          # nearest and most opposite basket for each row
        c = np.where(np.isfinite(C[i]), C[i], 0.0)
        c[i] = -9
        j = int(np.argmax(c))
        c[i] = 9
        q = int(np.argmin(c))
        r.update(near=rows[j]["name"], near_c=_r(C[i, j]), near_ov=_r(ov[i, j], 0), far=rows[q]["name"], far_c=_r(C[i, q]))
    pairs = sorted([dict(a=rows[i]["name"], b=rows[j]["name"], ai=rows[i]["id"], bi=rows[j]["id"], c=_r(C[i, j]), ov=_r(ov[i, j], 0))
                    for i in range(nb) for j in range(i + 1, nb) if np.isfinite(C[i, j])], key=lambda p: -p["c"])
    return dict(rows=rows, look=L, corr=[[_r(v) for v in r_] for r_ in C], overlap=[[_r(v, 0) for v in r_] for r_ in ov],
                alike=pairs[:8], opposite=pairs[::-1][:8])
