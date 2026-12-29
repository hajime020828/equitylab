r"""Baskets as lists of holdings and as price lines.

  listing()            → [dict(id, name, source, n, long, short, positions=[dict(code, w)])]   w sums to 1 in absolute value
  lines(tokens, days)  → dict(dates, lines=[dict(key, name, kind, c)], missing)

Baskets are those saved on the Baskets page (the library) and the CSV files (`code,shares,weight,name`, a negative
quantity is a short) in the folders of config.BASKETS. A token is a listing code (7203), an index (TOPIX, NKY, a
Bloomberg ticker such as "TPNBNK Index") or a basket ("b:banks").

A basket's line starts at 100 on the first day shown and holds the positions from there without rebalancing:
100 × (1 + Σ wᵢ (Pᵢ,t / Pᵢ,0 − 1)), on split-adjusted closes, so a split leaves no step. Weights come from the weight
column, else from shares × the last close (shares are read as today's shares: a file saved before a split holds the
old count, and the file does not say when it was saved), else equal.
"""
from __future__ import annotations

import csv
import glob
import os
import re

from . import bbg as B
from . import charts
from . import config
from . import sources as S
MAX_TOKENS = 24
ALIAS = {"TOPIX": "0000", "TPX": "0000", "TPX INDEX": "0000", "NKY": "NKY Index", "N225": "NKY Index", "NIKKEI": "NKY Index", "SPX": "SPX Index", "NDX": "NDX Index",
         "PRIME": "MKT Prime", "STANDARD": "MKT Stand", "GROWTH": "MKT Growth"}
_STOCK = re.compile(r"^[0-9][0-9A-Z]{3}$")


def _num(x):
    try:
        v = float(str(x).replace(",", "").strip())
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _read(path: str) -> list[dict]:
    rows = []
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                k = {(a or "").strip().lower(): (b or "").strip() for a, b in r.items()}
                code = (k.get("code") or k.get("ticker") or "").upper().split(" ")[0]
                if code.endswith(".T"):
                    code = code[:-2]
                if _STOCK.match(code):
                    rows.append(dict(code=code, shares=_num(k.get("shares")), weight=_num(k.get("weight"))))
    except (OSError, csv.Error, UnicodeDecodeError):
        return []
    return rows


def _files() -> dict[str, tuple[str, str]]:
    """id → (path, source); the first folder wins a name held by both."""
    out: dict[str, tuple[str, str]] = {}
    for folder in config.BASKETS:
        for p in sorted(glob.glob(os.path.join(folder, "*.csv"))):
            out.setdefault(os.path.splitext(os.path.basename(p))[0], (p, os.path.basename(os.path.dirname(os.path.dirname(p))) or folder))
    return out


def _weights(rows: list[dict], close: dict[str, float]) -> list[dict]:
    if any(r["weight"] for r in rows):
        raw = [(r["code"], r["weight"] or 0.0) for r in rows]
    elif any(r["shares"] for r in rows):
        raw = [(r["code"], (r["shares"] or 0.0) * (close.get(r["code"]) or 0.0)) for r in rows]
    else:
        raw = [(r["code"], 1.0) for r in rows]
    by: dict[str, float] = {}
    for c, w in raw:
        by[c] = by.get(c, 0.0) + w
    gross = sum(abs(w) for w in by.values())
    return [dict(code=c, w=round(w / gross, 6)) for c, w in sorted(by.items(), key=lambda kv: -abs(kv[1])) if w] if gross else []


def _closes(codes: list[str], days: int) -> tuple[list[str], dict[str, list]]:
    """Split-adjusted closes of up to any number of listings on one calendar."""
    dates, out = [], {}
    for i in range(0, len(codes), charts.MAX_CODES):
        part = codes[i:i + charts.MAX_CODES]
        d, rows = charts._archive(part, days, False) if S.jq_available() else charts._bbg(part, days)
        if len(d) > len(dates):
            dates = d
        out.update({c: dict(zip(d, x[3])) for c, x in rows.items()})
    return dates, {c: [m.get(d) for d in dates] for c, m in out.items()}


def _library() -> dict[str, list[dict]]:
    """The baskets saved on the Baskets page (basket\\store): id → rows like those of a file."""
    out = {}
    try:
        from .basket import store
        for b in store.list_baskets():
            g = store.get(b["name"])
            rows = []
            for code, q in g["positions"]:
                code, v = str(code).upper().split(" ")[0], _num(q)
                if _STOCK.match(code):
                    rows.append(dict(code=code, shares=v if g["unit"] == "shares" else None, weight=v if g["unit"] != "shares" else None))
            out[b["name"]] = rows
    except Exception:  # noqa: BLE001  no library on this machine: the files remain
        pass
    return out


def listing() -> list[dict]:
    lib = _library()
    files = dict(lib)
    files.update({k: _read(p) for k, (p, _) in _files().items() if k not in lib})
    need = sorted({r["code"] for rows in files.values() if not any(r["weight"] for r in rows) for r in rows if r["shares"]})
    close = {}
    if need:
        _, cl = _closes(need, 20)
        close = {c: next((v for v in reversed(x) if v is not None), None) for c, x in cl.items()}
    src = _files()
    out = []
    for k, rows in files.items():
        pos = _weights(rows, close)
        if pos:
            out.append(dict(id=k, name=k.replace("_", " "), source="library" if k in lib else src[k][1], n=len(pos), long=sum(1 for p in pos if p["w"] > 0), short=sum(1 for p in pos if p["w"] < 0), positions=pos))
    return out


def _fill(a: list) -> list:
    out, last = [], None
    for v in a:
        last = v if v is not None else last
        out.append(last)
    return out


def lines(tokens: list[str], days: int = 250) -> dict:
    tokens = list(dict.fromkeys(t.strip() for t in tokens if t and t.strip()))
    if not tokens:
        raise ValueError("no series")
    if len(tokens) > MAX_TOKENS:
        raise ValueError(f"at most {MAX_TOKENS} series in one panel")
    days = max(5, min(int(days), charts.MAX_DAYS))
    book = {b["id"].lower(): b for b in listing()} if any(t.lower().startswith("b:") for t in tokens) else {}
    plan, stocks, indices = [], set(), set()
    for t in tokens:
        if t.lower().startswith("b:"):
            b = book.get(t[2:].strip().lower())
            plan.append((t, "basket", b))
            stocks.update(p["code"] for p in (b or {}).get("positions", []))
        elif _STOCK.match(t.upper()):
            plan.append((t.upper(), "stock", None))
            stocks.add(t.upper())
        else:
            code = ALIAS.get(t.upper()) or (t if " " in t else t.upper() + " Index")
            if not charts._SERIES.match(code):
                plan.append((t, "index", None))
                continue
            plan.append((t, "index", code))
            indices.add(code)
    dates, cl = _closes(sorted(stocks), days) if stocks else ([], {})
    ix_dates, ix = [], {}
    if indices:
        ix_dates, rows = charts._archive(sorted(indices), days, True) if S.jq_available() else charts._bbg_index(sorted(indices), days)
        ix = {c: dict(zip(ix_dates, x[3])) for c, x in rows.items()}
    if not dates:
        dates = ix_dates
    names = {}
    if stocks:
        from . import stock
        uni = {u["code"]: u for u in stock.universe()}
        names = {c: (uni.get(c) or {}).get("name") or c for c in stocks}
    index_names = {}
    if indices:
        from . import market
        index_names = {("0000" if t == "TPX Index" else t): n for t, n, _ in market.BBG_INDICES}
        index_names.update({code: f"TSE {seg}" for seg, code in market.SEGMENTS})
        index_names.update({t + " Index": n for t, n in market.BBG_SECTORS})
    out, missing = [], []
    for key, kind, ref in plan:
        c = None
        if kind == "stock":
            c, name = cl.get(key), names.get(key, key)
        elif kind == "index" and ref:
            c, name = [ix[ref].get(d) for d in dates] if ref in ix else None, index_names.get(ref, key)
        elif kind == "basket" and ref:
            name, c = ref["name"], [None] * len(dates)
            px = {p["code"]: _fill(cl.get(p["code"]) or []) for p in ref["positions"]}
            base = {code: next((v for v in x if v is not None), None) for code, x in px.items()}
            for i in range(len(dates)):
                tot, seen = 0.0, False
                for p in ref["positions"]:
                    v, b0 = px[p["code"]][i] if px[p["code"]] else None, base[p["code"]]
                    if v is not None and b0:
                        tot += p["w"] * (v / b0 - 1)
                        seen = True
                c[i] = round(100 * (1 + tot), 4) if seen else None
        if not c or all(v is None for v in c):
            missing.append(key)
            continue
        out.append(dict(key=key, name=name, kind=kind, c=c))
    return dict(dates=dates, lines=out, missing=missing)
