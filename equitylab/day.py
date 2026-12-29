"""One market day: what happened, as facts.

  facts(date=None, uni="t500") → dict(date, dates, source, indices, overnight, macro, breadth, sectors, groups,
                                     contrib, movers, summary, brief)

Everything is computed from the price panel of the screener (closes and traded value of every listing, split-adjusted)
and the index series of the market page, so it works on BloombergDB alone. `summary` is a list of plain sentences;
`brief` is the same facts as text, written to be pasted into an AI together with an instruction. Nothing here says why
the market moved: prices do not hold reasons.

Contributions to TOPIX are approximate: each TOPIX member's return times its share of the members' total market
capitalisation at the previous close (the index itself is free-float weighted).
"""
from __future__ import annotations

import datetime
import threading

from . import bbg as B
from . import market
from . import screen
from . import sources as S
from . import stock
LIQ = 3e8                              # traded value a day, for the broad universes
UNIS = {"t100": "TOPIX 100", "t500": "TOPIX 500", "topix": "TOPIX", "prime": "Prime", "standard": "Standard", "growth": "Growth", "all": "All listings"}
_state: dict = dict(key=None, panel=None, facts={})
_lock = threading.Lock()


def _r(x, n=4):
    return round(x, n) if x is not None else None


def in_uni(u: dict, uni: str) -> bool:
    size = u.get("size") or ""
    if uni == "all":
        return True
    if uni in ("prime", "standard", "growth"):
        return u.get("market") == uni.capitalize()
    if uni == "topix":
        return size.startswith("TOPIX")
    if uni == "t500":
        return any(k in size for k in ("Core30", "Large70", "Mid400"))
    return any(k in size for k in ("Core30", "Large70"))


def _panel() -> dict:
    t = screen.table()
    key = (S.jq_available(), t["built"])
    with _lock:
        if _state["key"] != key:
            uni = {u["code"]: u for u in stock.universe()}
            p = screen._panel_archive() if S.jq_available() else B.panel(list(uni), screen.WIN)
            k = {name: i for i, name in enumerate(t["keys"])}
            p["mcap"] = {row[k["code"]]: row[k["mcap"]] for row in t["rows"]}
            p["uni"] = uni
            _state.update(key=key, panel=p, facts={})
        return _state["panel"]


def _world() -> list[tuple]:
    """(label, kind, dates, values) of the currencies, yields and commodities held."""
    out = []
    if S.jq_available():
        for sid, label, kind in market.WORLD:
            if "monthly" in label:
                continue
            v = S.jq("select Date, Value from mac_fred where SeriesId = ? and Value is not null order by Date desc limit 400", [sid])[::-1]
            if len(v) > 1:
                out.append((label, kind, [S.iso(r[0]) for r in v], [float(r[1]) for r in v]))
    else:
        by = market.bbg_series([t for t, _, _ in market.BBG_WORLD])
        for tk, label, kind in market.BBG_WORLD:
            if tk in by and len(by[tk][0]) > 1:
                out.append((label, kind, by[tk][0], by[tk][1]))
    return out


def _at(dates: list[str], day: str, strict: bool = False) -> int:
    """Index of the last observation on or before `day` (before it, when strict); -1 when there is none."""
    i = len(dates) - 1
    while i >= 0 and (dates[i] >= day if strict else dates[i] > day):
        i -= 1
    return i


def _index_stat(name: str, code: str, group: str, d: list[str], c: list[float], day: str, strict: bool) -> dict | None:
    i = _at(d, day, strict)
    if i < 1 or not c[i - 1]:
        return None
    chg = c[i] / c[i - 1] - 1
    rets = [c[k] / c[k - 1] - 1 for k in range(max(1, i - 249), i + 1) if c[k - 1]]
    rank = 1 + sum(1 for r in rets if (r < chg if chg < 0 else r > chg))
    streak, sign = 0, (chg > 0) - (chg < 0)
    for k in range(i, 0, -1):
        r = c[k] / c[k - 1] - 1 if c[k - 1] else 0
        if sign and ((r > 0) - (r < 0)) == sign:
            streak += 1
        else:
            break

    def ma(n):
        return _r(c[i] / (sum(c[i - n + 1:i + 1]) / n) - 1) if i >= n - 1 else None

    hi = max(c[max(0, i - 251):i + 1])
    out = dict(name=name, code=code, group=group, date=d[i], last=c[i], chg=_r(chg, 5), rank=rank, rank_of=len(rets), streak=streak * sign,
               ma25=ma(25), ma75=ma(75), ma200=ma(200), from_high=_r(c[i] / hi - 1))
    out.update({k: v for k, v in market.returns(d[:i + 1], c[:i + 1]).items() if k != "r1d"})
    return out


def _build(day: str, i: int, p: dict, uni_key: str) -> dict:
    dates, uni, mcap = p["dates"], p["uni"], p["mcap"]
    m = market.overview()
    # ── every company on the day ──
    rows = []
    n_hi = n_lo = n_a25 = n_25 = 0
    tot_va, va_hist = 0.0, [0.0] * 20
    for code, c in p["c"].items():
        u = uni.get(code)
        if not u or u.get("sector") in ("Not in TSE-33", "", None):
            continue
        va = p["va"].get(code) or []
        if va:
            tot_va += va[i] or 0
            for k in range(20):
                if i - 1 - k >= 0:
                    va_hist[k] += va[i - 1 - k] or 0
        if c[i] is None or i < 1 or c[i - 1] is None:
            continue
        r = c[i] / c[i - 1] - 1
        past = [x for x in c[max(0, i - 252):i] if x is not None]
        hi = i >= 252 and len(past) > 200 and c[i] > max(past)
        lo = i >= 252 and len(past) > 200 and c[i] < min(past)
        w25 = [x for x in c[max(0, i - 24):i + 1] if x is not None]
        if len(w25) >= 20:
            n_25 += 1
            n_a25 += c[i] > sum(w25) / len(w25)
        n_hi += hi
        n_lo += lo
        vs = [x for x in (va[max(0, i - 20):i] if va else []) if x]
        adv = sum(vs) / len(vs) if vs else None
        last = next((x for x in reversed(c) if x is not None), None)
        cap = mcap.get(code)
        rows.append(dict(code=code, name=u["name"], name_jp=u.get("name_jp") or "", sector=u["sector"], size=u.get("size") or "", market=u.get("market") or "",
                         close=c[i], r=r, va=va[i] if va else None, adv=adv, x=(va[i] / adv) if va and va[i] and adv else None, hi=hi, lo=lo,
                         cap=cap * c[i - 1] / last if cap and last else None, u=in_uni(u, uni_key)))
    up, down = sum(1 for x in rows if x["r"] > 0), sum(1 for x in rows if x["r"] < 0)
    va20 = sum(va_hist) / 20 if any(va_hist) else None
    breadth = dict(n=len(rows), up=up, down=down, flat=len(rows) - up - down, up_share=_r(up / len(rows)) if rows else None, va=tot_va, va20=va20,
                   va_vs20=_r(tot_va / va20 - 1) if va20 else None, hi=n_hi if i >= 252 else None, lo=n_lo if i >= 252 else None,
                   above25=_r(n_a25 / n_25) if n_25 else None)

    def wret(sel):                                              # capitalisation-weighted return of a group
        a = b = 0.0
        for x in sel:
            if x["cap"]:
                a += x["cap"] * x["r"]
                b += x["cap"]
        return _r(a / b, 5) if b else None

    def grp(label, f):
        sel = [x for x in rows if f(x)]
        return dict(name=label, n=len(sel), r=wret(sel), up_share=_r(sum(1 for x in sel if x["r"] > 0) / len(sel)) if sel else None) if sel else None

    groups = [g for g in (grp("TOPIX Core30", lambda x: x["size"] == "TOPIX Core30"), grp("TOPIX Large70", lambda x: x["size"] == "TOPIX Large70"),
                          grp("TOPIX Mid400", lambda x: x["size"] == "TOPIX Mid400"), grp("TOPIX Small", lambda x: x["size"].startswith("TOPIX Small")),
                          grp("Prime", lambda x: x["market"] == "Prime"), grp("Standard", lambda x: x["market"] == "Standard"),
                          grp("Growth", lambda x: x["market"] == "Growth")) if g]

    # ── indices, overnight, macro ──
    indices, overnight = [], []
    for ix in m["indices"]:
        s = m["series"].get(ix["code"])
        if not s:
            continue
        glob = ix["group"] == "global"
        st = _index_stat(ix["name"], ix["code"], ix["group"], s["d"], s["c"], day, glob)
        if st and (glob or st["date"] == day):
            (overnight if glob else indices).append(st)
    macro = []
    for label, kind, d, c in _world():
        k = _at(d, day)
        if k >= 1:
            macro.append(dict(name=label, kind=kind, date=d[k], last=c[k], chg=_r(c[k] - c[k - 1], 4) if kind == "yield" else _r(c[k] / c[k - 1] - 1, 5),
                              w=(_r(c[k] - c[k - 5], 4) if kind == "yield" else _r(c[k] / c[k - 5] - 1, 5)) if k >= 5 else None))

    # ── sectors: the sector indices when held, otherwise the constituents ──
    sectors = []
    for sx in m["sectors"]:
        s = (m.get("sector_series") or {}).get(sx.get("code"))
        if s:
            k = _at(s["d"], day)
            if k >= 1 and s["d"][k] == day:
                sel = [x for x in rows if x["sector"] == sx["name"]]
                sectors.append(dict(name=sx["name"], r=_r(s["c"][k] / s["c"][k - 1] - 1, 5), w=_r(s["c"][k] / s["c"][k - 5] - 1, 5) if k >= 5 else None,
                                    n=len(sel), up_share=_r(sum(1 for x in sel if x["r"] > 0) / len(sel)) if sel else None))
    basis = "sector indices"
    if len(sectors) < 30:
        basis = "constituents weighted by market capitalisation"
        sectors = [dict(name=g["name"], r=g["r"], w=None, n=g["n"], up_share=g["up_share"]) for g in (grp(sec, lambda x, sec=sec: x["sector"] == sec) for sec in sorted({x["sector"] for x in rows})) if g and g["r"] is not None]
    sectors.sort(key=lambda s: -(s["r"] or 0))

    # ── contributions to TOPIX (approximate) ──
    tp = [x for x in rows if x["size"].startswith("TOPIX") and x["cap"]]
    tot = sum(x["cap"] for x in tp)
    for x in tp:
        x["contrib"] = x["cap"] * x["r"] / tot
    slim = lambda x, **kw: dict(code=x["code"], name=x["name"], name_jp=x["name_jp"], sector=x["sector"], close=x["close"], r=_r(x["r"], 5), va=x["va"], **kw)  # noqa: E731
    by_c = sorted(tp, key=lambda x: x["contrib"])
    contrib = dict(basis="market capitalisation at the previous close, TOPIX members", approx=_r(sum(x["contrib"] for x in tp), 5) if tp else None,
                   up=[slim(x, contrib=_r(x["contrib"], 6)) for x in by_c[::-1][:10] if x["contrib"] > 0],
                   down=[slim(x, contrib=_r(x["contrib"], 6)) for x in by_c[:10] if x["contrib"] < 0])
    sec_c: dict = {}
    for x in tp:
        sec_c[x["sector"]] = sec_c.get(x["sector"], 0.0) + x["contrib"]
    contrib["sectors"] = [dict(name=k, contrib=_r(v, 6)) for k, v in sorted(sec_c.items(), key=lambda kv: kv[1])]

    # ── movers within the universe ──
    broad = uni_key not in ("t100", "t500")
    sel = [x for x in rows if x["u"] and (not broad or (x["adv"] or 0) >= LIQ)]
    by_r = sorted(sel, key=lambda x: x["r"])
    movers = dict(universe=UNIS[uni_key], floor=LIQ if broad else None, n=len(sel),
                  up=[slim(x) for x in by_r[::-1][:10] if x["r"] > 0], down=[slim(x) for x in by_r[:10] if x["r"] < 0],
                  active=[slim(x) for x in sorted((x for x in sel if x["va"]), key=lambda x: -x["va"])[:10]],
                  surge=[slim(x, times=_r(x["x"], 2)) for x in sorted((x for x in sel if x["x"]), key=lambda x: -x["x"])[:10]],
                  hi=[slim(x) for x in sorted((x for x in sel if x["hi"]), key=lambda x: -(x["cap"] or 0))[:12]], n_hi=sum(1 for x in sel if x["hi"]),
                  lo=[slim(x) for x in sorted((x for x in sel if x["lo"]), key=lambda x: -(x["cap"] or 0))[:12]], n_lo=sum(1 for x in sel if x["lo"]))

    out = dict(date=day, source="J-Quants archive" if S.jq_available() else "BloombergDB", universe=uni_key, indices=indices, overnight=overnight, macro=macro,
               breadth=breadth, sectors=sectors, sector_basis=basis, groups=groups, contrib=contrib, movers=movers)
    out["earnings"] = _earnings(day, dates[i - 1] if i else None, rows, i == len(dates) - 1)
    out["factors"] = _factors(uni_key) if i == len(dates) - 1 else None
    out["summary"] = _summary(out)
    out["brief"] = _brief(out)
    return out


# ── words ────────────────────────────────────────────────────────────────────────────────────────────
def _pct(v, d=2):
    return "–" if v is None else ("+" if v > 0 else "−" if v < 0 else "") + f"{abs(v) * 100:.{d}f}%"


def _num(v, d=2):
    return "–" if v is None else f"{v:,.{d}f}"


def _yen(v):
    if v is None:
        return "–"
    a = abs(v)
    return ("−" if v < 0 else "") + "¥" + (f"{a / 1e12:.2f}tn" if a >= 1e12 else f"{a / 1e9:.1f}bn" if a >= 1e9 else f"{a / 1e6:.0f}mn")


def _ord(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _move(ix):
    v = "rose" if ix["chg"] > 0 else "fell" if ix["chg"] < 0 else "was flat"
    s = f"{ix['name']} {v} {abs(ix['chg']) * 100:.2f}% to {_num(ix['last'])}" if ix["chg"] else f"{ix['name']} was flat at {_num(ix['last'])}"
    if ix["chg"] and ix["rank"] <= 10 and ix["rank_of"] >= 120:
        s += f", its {'largest' if ix['rank'] == 1 else _ord(ix['rank']) + ' largest'} {'rise' if ix['chg'] > 0 else 'fall'} in {ix['rank_of']} sessions"
    return s


CLOSE = "15:30"                        # an announcement at or after the close moves the price the next session


def _earnings(day: str, prev: str | None, rows: list[dict], latest: bool) -> dict | None:
    """Results the day's prices answered (announced during the session, or after the previous close), those announced after
    the close, and for the latest day the announcements expected next. BloombergDB only: consensus and the calendar are its."""
    if S.jq_available():
        return None
    from . import bbg as B
    by = {x["code"]: x for x in rows if x["u"]}
    try:
        ev = B._records(B.mod().get_events, None, "earnings", start=prev or day, end=day, cols=B._EV)
    except Exception:  # noqa: BLE001  a database without the events table
        return None
    react, after = [], []
    for e in ev:
        code, d, t = str(e.get("ticker") or "")[:4], B.iso(e.get("event_date")), str(e.get("note") or "")[:5]
        x = by.get(code)
        if not x or not d:
            continue
        act, est = B.num(e.get("val1")), B.num(e.get("val2")) or None
        row = dict(code=code, name=x["name"], name_jp=x["name_jp"], sector=x["sector"], period=str(e.get("subtype") or ""), date=d, time=t, eps=act, est=est,
                   surprise=B.sym(act, est) if est is not None and act is not None else None, r=_r(x["r"], 5), cap=x["cap"])
        late = t >= CLOSE or not t
        if d == day and late:
            after.append(row)
        elif (d == day and not late) or (d == prev and late and prev != day):
            react.append(row)
    key = lambda r: -(r["cap"] or 0)  # noqa: E731
    out = dict(react=sorted(react, key=key)[:25], n_react=len(react), after=sorted(after, key=key)[:25], n_after=len(after), next=None)
    if latest:
        t = screen.table()
        k = {n: j for j, n in enumerate(t["keys"])}
        if "next_earn" in k:
            lim = (datetime.date.fromisoformat(day) + datetime.timedelta(days=14)).isoformat()
            nx = [dict(code=r[0], name=by[r[0]]["name"], date=r[k["next_earn"]], cap=by[r[0]]["cap"]) for r in t["rows"]
                  if r[0] in by and r[k["next_earn"]] and day < r[k["next_earn"]] <= lim]
            days: dict = {}
            for x in sorted(nx, key=lambda x: (x["date"], -(x["cap"] or 0))):
                days.setdefault(x["date"], []).append(dict(code=x["code"], name=x["name"]))
            out["next"] = [dict(date=d, n=len(v), names=v[:12]) for d, v in sorted(days.items())]
            n_est = sum(1 for r in t["rows"] if r[0] in by and r[k["next_earn"]] and day < r[k["next_earn"]] <= lim and r[k["next_est"]])
            out["next_basis"] = "Bloomberg expected report dates" + (f"; {n_est} estimated from last year's date" if n_est else "")
    return out


def _factors(uni_key: str) -> list[dict] | None:
    try:
        from . import factors
        f = factors.table(uni_key)
    except Exception:  # noqa: BLE001  the day stands without it
        return None
    return [dict(name=x["name"], d1=x["ls"].get("d1"), w1=x["ls"].get("w1"), m1=x["ls"].get("m1"), top=x["q"].get("d1", [None] * 5)[4], bottom=x["q"].get("d1", [None])[0]) for x in f["factors"]]


def _summary(o: dict) -> list[str]:
    out, b = [], o["breadth"]
    ix = {x["code"]: x for x in o["indices"]}
    tp, nk = ix.get("0000"), ix.get("NKY Index")
    if tp:
        s = _move(tp)
        if nk:
            s += "; the " + _move(nk)
        out.append(s + ".")
        pos = []
        if abs(tp["streak"]) >= 2:
            pos.append(f"{abs(tp['streak'])} sessions {'up' if tp['streak'] > 0 else 'down'} in a row")
        if tp["from_high"] is not None:
            pos.append("at its 52-week high" if tp["from_high"] == 0 else f"{abs(tp['from_high']) * 100:.1f}% below its 52-week high")
        if tp["ma25"] is not None:
            pos.append(f"{_pct(tp['ma25'], 1)} against its 25-day average" + (f" and {_pct(tp['ma200'], 1)} against its 200-day" if tp["ma200"] is not None else ""))
        if pos:
            out.append("TOPIX is " + ", ".join(pos) + ".")
    if b["n"]:
        s = f"{b['up']:,} companies rose and {b['down']:,} fell ({b['up_share'] * 100:.0f}% rising)"
        if b["va"]:
            s += f"; {_yen(b['va'])} traded" + (f", {_pct(b['va_vs20'], 0)} on the 20-day average" if b["va_vs20"] is not None else "")
        out.append(s + ".")
    sec = o["sectors"]
    if sec:
        ups = sum(1 for s in sec if (s["r"] or 0) > 0)
        out.append(f"{ups} of {len(sec)} sectors rose. Best: " + ", ".join(f"{s['name']} {_pct(s['r'], 1)}" for s in sec[:3]) + ". Worst: "
                   + ", ".join(f"{s['name']} {_pct(s['r'], 1)}" for s in sec[::-1][:3]) + ".")
    g = {x["name"]: x for x in o["groups"]}
    if "TOPIX Core30" in g and "TOPIX Small" in g:
        out.append(f"By size: TOPIX Core30 {_pct(g['TOPIX Core30']['r'])}, Large70 {_pct(g.get('TOPIX Large70', {}).get('r'))}, Mid400 {_pct(g.get('TOPIX Mid400', {}).get('r'))}, "
                   f"Small {_pct(g['TOPIX Small']['r'])}" + (f"; Growth market {_pct(g['Growth']['r'])}" if "Growth" in g else "") + " (constituents, capitalisation-weighted).")
    c = o["contrib"]
    if c["down"] or c["up"]:
        f = lambda x: f"{x['name']} ({_pct(x['r'], 1)}, {'+' if x['contrib'] > 0 else '−'}{abs(x['contrib']) * 100:.2f}pt)"  # noqa: E731
        parts = []
        if c["down"]:
            parts.append("Largest drags on TOPIX: " + ", ".join(f(x) for x in c["down"][:3]))
        if c["up"]:
            parts.append("largest supports: " + ", ".join(f(x) for x in c["up"][:3]))
        out.append("; ".join(parts) + " (approximate).")
    if b["hi"] is not None:
        out.append(f"{b['hi']} companies closed at a new 52-week high and {b['lo']} at a new low" + (f"; {b['above25'] * 100:.0f}% are above their 25-day average" if b["above25"] is not None else "") + ".")
    ov = [f"{x['name']} {_pct(x['chg'])} ({x['date'][5:]})" for x in o["overnight"][:3]]
    mc = [f"{x['name']} {_num(x['last'], 2)}" + (f" ({'+' if x['chg'] > 0 else '−'}{abs(x['chg']):.2f}pt)" if x["kind"] == "yield" else f" ({_pct(x['chg'])})") for x in o["macro"] if x["name"] in ("USD/JPY", "Japan 10-year yield", "US 10-year yield", "VIX")]
    if ov or mc:
        out.append(("Before the session: " + ", ".join(ov) + ". " if ov else "") + ("Rates and currencies: " + ", ".join(mc) + "." if mc else ""))
    return out


def _brief(o: dict) -> str:
    """The facts as text, for an AI to write from."""
    b, L = o["breadth"], []
    add = L.append
    add(f"DATE: {o['date']} (Tokyo). SOURCE: {o['source']}. All figures are closing prices; changes are against the previous close.")
    add("\nSUMMARY\n" + "\n".join("- " + s for s in o["summary"]))
    add("\nINDICES (last, 1 day, 1 week, 1 month, year to date; position)")
    for x in o["indices"]:
        add(f"- {x['name']}: {_num(x['last'])}, {_pct(x['chg'])}, 1W {_pct(x.get('r1w'), 1)}, 1M {_pct(x.get('r1m'), 1)}, YTD {_pct(x.get('ytd'), 1)}; "
            f"{_ord(x['rank'])} largest {'rise' if x['chg'] > 0 else 'fall'} in {x['rank_of']} sessions; streak {x['streak']:+d} sessions; "
            f"vs 25-day average {_pct(x['ma25'], 1)}, vs 200-day {_pct(x['ma200'], 1)}; from 52-week high {_pct(x['from_high'], 1)}")
    if o["overnight"]:
        add("\nOVERSEAS, LAST CLOSE BEFORE THE TOKYO SESSION")
        for x in o["overnight"]:
            add(f"- {x['name']} ({x['date']}): {_num(x['last'])}, {_pct(x['chg'])}, 1W {_pct(x.get('r1w'), 1)}")
    if o["macro"]:
        add("\nRATES, CURRENCIES, COMMODITIES (latest held on or before the date)")
        for x in o["macro"]:
            add(f"- {x['name']} ({x['date']}): {_num(x['last'], 3 if x['kind'] == 'yield' else 2)}, 1 day " + (f"{x['chg']:+.3f}pt" if x["kind"] == "yield" else _pct(x["chg"])))
    add(f"\nBREADTH ({b['n']:,} listed companies, ETFs and REITs left out)")
    add(f"- rose {b['up']:,}, fell {b['down']:,}, unchanged {b['flat']:,}; traded value {_yen(b['va'])}, {_pct(b['va_vs20'], 0)} on the 20-day average")
    if b["hi"] is not None:
        add(f"- new 52-week highs {b['hi']}, new lows {b['lo']}; above the 25-day average {b['above25'] * 100:.0f}%" if b["above25"] is not None else f"- new 52-week highs {b['hi']}, new lows {b['lo']}")
    add("\nSIZE AND MARKET SEGMENT (constituents, capitalisation-weighted; share of companies rising)")
    for g in o["groups"]:
        add(f"- {g['name']}: {_pct(g['r'])}, {g['up_share'] * 100:.0f}% rising, {g['n']} companies")
    add(f"\nSECTORS, BEST TO WORST ({o['sector_basis']}; 1 day, 1 week, share of companies rising)")
    for s in o["sectors"]:
        add(f"- {s['name']}: {_pct(s['r'])}" + (f", 1W {_pct(s['w'], 1)}" if s["w"] is not None else "") + (f", {s['up_share'] * 100:.0f}% rising" if s["up_share"] is not None else ""))
    c = o["contrib"]
    stock_line = lambda x, extra="": f"- {x['code']} {x['name']}" + (f" / {x['name_jp']}" if x["name_jp"] else "") + f" [{x['sector']}]: {_pct(x['r'], 1)}, close {_num(x['close'], 1)}{extra}"  # noqa: E731
    add(f"\nCONTRIBUTION TO TOPIX, APPROXIMATE ({c['basis']}; percentage points)")
    add("Largest drags:")
    for x in c["down"]:
        add(stock_line(x, f", {x['contrib'] * 100:+.3f}pt"))
    add("Largest supports:")
    for x in c["up"]:
        add(stock_line(x, f", {x['contrib'] * 100:+.3f}pt"))
    mv = o["movers"]
    add(f"\nSTOCKS WITHIN {mv['universe'].upper()} ({mv['n']} companies" + (", traded value of ¥300mn a day or more" if mv["floor"] else "") + ")")
    add("Largest rises:")
    for x in mv["up"]:
        add(stock_line(x, f", traded {_yen(x['va'])}"))
    add("Largest falls:")
    for x in mv["down"]:
        add(stock_line(x, f", traded {_yen(x['va'])}"))
    add("Most traded:")
    for x in mv["active"]:
        add(stock_line(x, f", traded {_yen(x['va'])}"))
    add("Traded value against the 20-day average:")
    for x in mv["surge"][:6]:
        add(stock_line(x, f", {x['times']:.1f} times the average"))
    if mv["hi"] or mv["lo"]:
        add(f"New 52-week highs ({mv['n_hi']}): " + (", ".join(f"{x['code']} {x['name']}" for x in mv["hi"]) or "none"))
        add(f"New 52-week lows ({mv['n_lo']}): " + (", ".join(f"{x['code']} {x['name']}" for x in mv["lo"]) or "none"))
    fa, er = o.get("factors"), o.get("earnings")
    if fa:
        add(f"\nFACTORS ({mv['universe']}; the best fifth less the worst fifth by the scores of the day before, equal-weighted)")
        for x in fa:
            if x["d1"] is not None:
                add(f"- {x['name']}: {_pct(x['d1'])} on the day (best fifth {_pct(x['top'])}, worst fifth {_pct(x['bottom'])}), {_pct(x['w1'], 1)} over the week")
    if er and (er["react"] or er["after"]):
        add(f"\nEARNINGS ({mv['universe']}; surprise = EPS against the consensus before the announcement)")
        if er["react"]:
            add(f"Results the day's prices answered ({er['n_react']}):")
            for x in er["react"][:15]:
                sur = f", EPS {x['eps']:.1f} against {x['est']:.1f} expected ({_pct(x['surprise'], 0)})" if x["surprise"] is not None else ""
                add(f"- {x['code']} {x['name']} ({x['period']}, announced {x['date']} {x['time']}): share price {_pct(x['r'])}{sur}")
        if er["after"]:
            add(f"Announced after the close ({er['n_after']}), the price answers next session: " + ", ".join(f"{x['code']} {x['name']}" for x in er["after"][:15]))
    if er and er.get("next"):
        add(f"Announcements expected next ({er.get('next_basis') or 'dates may change'}): " + "; ".join(f"{d['date']} {d['n']} companies" + (" (" + ", ".join(n["name"] for n in d["names"][:4]) + ")" if d["names"] else "") for d in er["next"][:8]))
    add("\nNOT IN THE DATA: the reasons for the moves (news, policy, economic releases) and anything during the session.")
    return "\n".join(L)


def facts(date: str | None = None, uni: str = "t500") -> dict:
    if uni not in UNIS:
        raise ValueError("unknown universe")
    p = _panel()
    dates = p["dates"]
    first = 252 if len(dates) > 260 else min(21, len(dates) - 1)       # a date needs a year behind it for the 52-week figures
    day = date or dates[-1]
    if day not in dates[first:]:
        raise ValueError(f"no market day {day} in the window held ({dates[first]} to {dates[-1]})")
    key = (day, uni)
    with _lock:
        hit = _state["facts"].get(key)
    if hit is None:
        hit = _build(day, dates.index(day), p, uni)
        hit["dates"] = dates[first:]
        with _lock:
            if len(_state["facts"]) > 40:
                _state["facts"].clear()
            _state["facts"][key] = hit
    return hit
