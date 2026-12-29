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




CLOSE_TIME = "15:30"          # TSE cash close (since 2024-11-05). An announcement at or after it moves the price the next day
