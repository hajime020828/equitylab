"""Technical indicators on a daily close series. Standard library only.

Inputs are plain lists on a trading calendar, with None where there is no price. Every function forward-fills first
(a day without a trade keeps the previous close), so None appears in the output only before the first price or
before an indicator has enough history.

  series(c, bench)    arrays for the Technical tab
  snapshot(c, bench)  the latest value of each, for the summary card and the screener (same definitions)
"""
from __future__ import annotations

import math

ANN = math.sqrt(252)
MA = (25, 75, 200)                 # the moving averages in common use in Japan
BB_N, BB_K = 20, 2.0
RSI_N = 14
MACD = (12, 26, 9)
BETA_N = 250


def ffill(a: list) -> list:
    out, last = [], None
    for x in a:
        if x is not None:
            last = x
        out.append(last)
    return out


def _head(a: list) -> int:
    i = 0
    while i < len(a) and a[i] is None:
        i += 1
    return i


def sma(a: list, n: int) -> list:
    i0, out, s = _head(a), [None] * len(a), 0.0
    for i in range(i0, len(a)):
        s += a[i]
        if i - i0 >= n:
            s -= a[i - n]
        if i - i0 >= n - 1:
            out[i] = s / n
    return out


def rstd(a: list, n: int) -> list:
    """Rolling standard deviation (population, as Bollinger bands are defined)."""
    i0, out, s, ss = _head(a), [None] * len(a), 0.0, 0.0
    for i in range(i0, len(a)):
        s += a[i]
        ss += a[i] * a[i]
        if i - i0 >= n:
            s -= a[i - n]
            ss -= a[i - n] * a[i - n]
        if i - i0 >= n - 1:
            out[i] = math.sqrt(max(0.0, ss / n - (s / n) ** 2))
    return out


def ema(a: list, n: int) -> list:
    """Exponential average, seeded with the simple average of the first n values."""
    i0, out, k = _head(a), [None] * len(a), 2.0 / (n + 1)
    if len(a) - i0 < n:
        return out
    e = sum(a[i0:i0 + n]) / n
    out[i0 + n - 1] = e
    for i in range(i0 + n, len(a)):
        e += (a[i] - e) * k
        out[i] = e
    return out


def rsi(a: list, n: int = RSI_N) -> list:
    """Wilder's RSI, 0 to 100."""
    i0, out = _head(a), [None] * len(a)
    if len(a) - i0 <= n:
        return out
    up = dn = 0.0
    for i in range(i0 + 1, i0 + n + 1):
        d = a[i] - a[i - 1]
        up += max(d, 0.0)
        dn += max(-d, 0.0)
    up, dn = up / n, dn / n
    out[i0 + n] = 100.0 if dn == 0 and up > 0 else 50.0 if dn == 0 else 100.0 - 100.0 / (1.0 + up / dn)
    for i in range(i0 + n + 1, len(a)):
        d = a[i] - a[i - 1]
        up = (up * (n - 1) + max(d, 0.0)) / n
        dn = (dn * (n - 1) + max(-d, 0.0)) / n
        out[i] = 100.0 if dn == 0 and up > 0 else 50.0 if dn == 0 else 100.0 - 100.0 / (1.0 + up / dn)
    return out


def macd(a: list, fast: int = MACD[0], slow: int = MACD[1], sig: int = MACD[2]) -> tuple[list, list, list]:
    """(MACD line, signal line, histogram)."""
    ef, es = ema(a, fast), ema(a, slow)
    line = [f - s if f is not None and s is not None else None for f, s in zip(ef, es)]
    signal = ema(line, sig)
    hist = [m - s if m is not None and s is not None else None for m, s in zip(line, signal)]
    return line, signal, hist


def logret(a: list) -> list:
    out = [None] * len(a)
    for i in range(1, len(a)):
        if a[i] and a[i - 1]:
            out[i] = math.log(a[i] / a[i - 1])
    return out


def rvol(a: list, n: int) -> list:
    """Realized volatility: sample standard deviation of the last n daily log returns, annualized."""
    r = logret(a)
    i0, out, s, ss = _head(r), [None] * len(a), 0.0, 0.0
    for i in range(i0, len(r)):
        s += r[i]
        ss += r[i] * r[i]
        if i - i0 >= n:
            s -= r[i - n]
            ss -= r[i - n] * r[i - n]
        if i - i0 >= n - 1:
            out[i] = math.sqrt(max(0.0, (ss - s * s / n) / (n - 1))) * ANN
    return out


def _pairs(a: list, b: list) -> list:
    """Daily simple returns of both series on the days when both have one."""
    out = [None] * len(a)
    for i in range(1, len(a)):
        if a[i] and a[i - 1] and b[i] and b[i - 1]:
            out[i] = (a[i] / a[i - 1] - 1, b[i] / b[i - 1] - 1)
    return out


def _beta(sx, sy, sxx, syy, sxy, k) -> tuple:
    vx, vy, cov = sxx - sx * sx / k, syy - sy * sy / k, sxy - sx * sy / k
    beta = cov / vx if vx > 0 else None
    corr = cov / math.sqrt(vx * vy) if vx > 0 and vy > 0 else None
    return beta, corr


def rbeta(a: list, b: list, n: int = BETA_N) -> list:
    """Rolling beta of a against b over n days (needs returns on at least 80% of them)."""
    p, out = _pairs(a, b), [None] * len(a)
    sx = sy = sxx = sxy = syy = 0.0
    k = 0
    for i in range(len(p)):
        if p[i]:
            y, x = p[i]
            sx += x; sy += y; sxx += x * x; sxy += x * y; syy += y * y; k += 1
        if i >= n and p[i - n]:
            y, x = p[i - n]
            sx -= x; sy -= y; sxx -= x * x; sxy -= x * y; syy -= y * y; k -= 1
        if i >= n - 1 and k >= 0.8 * n:
            out[i] = _beta(sx, sy, sxx, syy, sxy, k)[0]
    return out


def _rl(a: list, k: int) -> list:
    return [round(x, k) if x is not None else None for x in a]


def series(c: list, bench: list | None = None) -> dict:
    """Indicator arrays, as long as c."""
    a = ffill(c)
    mid, sd = sma(a, BB_N), rstd(a, BB_N)
    m, s, h = macd(a)
    out = {f"ma{n}": _rl(sma(a, n), 2) for n in MA}
    out.update(bbu=_rl([x + BB_K * y if x is not None else None for x, y in zip(mid, sd)], 2),
               bbl=_rl([x - BB_K * y if x is not None else None for x, y in zip(mid, sd)], 2),
               rsi=_rl(rsi(a), 1), macd=_rl(m, 3), macd_sig=_rl(s, 3), macd_hist=_rl(h, 3),
               vol20=_rl(rvol(a, 20), 4), vol60=_rl(rvol(a, 60), 4),
               beta=_rl(rbeta(a, ffill(bench)), 3) if bench else [None] * len(c))
    return out


def snapshot(c: list, bench: list | None = None, full: bool = True) -> dict:
    """Latest values. c must end on the last traded day. With full=False the MACD pass is skipped (screener)."""
    a = ffill(c)
    n = len(a)
    if not n or a[-1] is None:
        return {}
    last = a[-1]
    i0 = _head(a)
    out = {}
    for k in MA:
        out[f"ma{k}"] = sum(a[-k:]) / k if n - i0 >= k else None
        out[f"ma{k}_dev"] = last / out[f"ma{k}"] - 1 if out[f"ma{k}"] else None
    out["rsi"] = rsi(a)[-1]
    r = [x for x in logret(a) if x is not None]

    def vol(k):
        if len(r) < k:
            return None
        w = r[-k:]
        mu = sum(w) / k
        return math.sqrt(sum((x - mu) ** 2 for x in w) / (k - 1)) * ANN

    out.update(vol20=vol(20), vol60=vol(60), vol250=vol(250))
    yr = [x for x in c[-252:] if x is not None]
    out.update(hi52=max(yr), lo52=min(yr), hi52_dev=last / max(yr) - 1, lo52_dev=last / min(yr) - 1)
    out.update(beta=None, corr=None)
    if bench:
        p = [x for x in _pairs(a, ffill(bench))[-BETA_N:] if x]
        if len(p) >= 0.8 * BETA_N:
            sx = sum(x for _, x in p); sy = sum(y for y, _ in p)
            out["beta"], out["corr"] = _beta(sx, sy, sum(x * x for _, x in p), sum(y * y for y, _ in p), sum(x * y for y, x in p), len(p))
    if full:
        m, s, h = macd(a)
        out.update(macd=m[-1], macd_sig=s[-1], macd_hist=h[-1],
                   bb_pos=None)
        mid, sd = sma(a, BB_N)[-1], rstd(a, BB_N)[-1]
        if mid is not None and sd:
            out["bb_pos"] = (last - mid) / (BB_K * sd)             # -1 = lower band, +1 = upper band
        # days since the 25-day average last crossed the 75-day average (positive: above)
        f, sl = sma(a, MA[0]), sma(a, MA[1])
        cross = None
        if f[-1] is not None and sl[-1] is not None:
            up = f[-1] > sl[-1]
            j = n - 1
            while j > 0 and f[j - 1] is not None and sl[j - 1] is not None and (f[j - 1] > sl[j - 1]) == up:
                j -= 1
            if j > 0 and f[j - 1] is not None and sl[j - 1] is not None:
                cross = dict(up=up, days=n - 1 - j)
        out["cross"] = cross
    return {k: (round(v, 5) if isinstance(v, float) else v) for k, v in out.items()}
