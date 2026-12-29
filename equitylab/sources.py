"""Read-only access to the data that already exists on this machine.

  jq      J-Quants archive (DuckDB, frozen at 2026-11-24): prices, margin, short positions, earnings summaries
  edinet  annual securities reports (SQLite, EAV facts)
  tdnet   timely disclosures (SQLite)
  bbg     BloombergDB, used only to extend prices past the end of the archive

Nothing here writes. Codes going in and out are 4 characters; the archive's equity tables use 5 (code + '0').
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading

from . import bbg
from . import config
_local = threading.local()
_jq_root = None
_jq_lock = threading.Lock()

SECTOR_EN = {
    "水産農林業": "Fishery, Agriculture & Forestry", "鉱業": "Mining", "建設業": "Construction", "食料品": "Foods",
    "繊維製品": "Textiles & Apparels", "パルプ紙": "Pulp & Paper", "化学": "Chemicals", "医薬品": "Pharmaceutical",
    "石油石炭製品": "Oil & Coal Products", "ゴム製品": "Rubber Products", "ガラス土石製品": "Glass & Ceramics Products",
    "鉄鋼": "Iron & Steel", "非鉄金属": "Nonferrous Metals", "金属製品": "Metal Products", "機械": "Machinery",
    "電気機器": "Electric Appliances", "輸送用機器": "Transportation Equipment", "精密機器": "Precision Instruments",
    "その他製品": "Other Products", "電気ガス業": "Electric Power & Gas", "陸運業": "Land Transportation",
    "海運業": "Marine Transportation", "空運業": "Air Transportation", "倉庫運輸関連業": "Warehousing & Harbor Transportation",
    "情報通信業": "Information & Communication", "卸売業": "Wholesale Trade", "小売業": "Retail Trade", "銀行業": "Banks",
    "証券商品先物取引業": "Securities & Commodity Futures", "保険業": "Insurance", "その他金融業": "Other Financing Business",
    "不動産業": "Real Estate", "サービス業": "Services",
}
_SEP = str.maketrans("", "", "・･、,， 　")
MARKET_EN = {"プライム": "Prime", "スタンダード": "Standard", "グロース": "Growth", "その他": "Other"}
MARGIN_EN = {"貸借": "Loan-trading issue", "信用": "Standardized margin issue", "制度信用": "Standardized margin issue"}


def sector_en(s) -> str:
    k = str(s or "").translate(_SEP)
    return "Not in TSE-33" if k in ("その他", "-", "") else SECTOR_EN.get(k, str(s))


# ── J-Quants archive ─────────────────────────────────────────────────────────────────────────────────
def jq_available() -> bool:
    """True when the archive is the source of prices and financials on this machine (config.SOURCE)."""
    if config.SOURCE == "bbg" or not os.path.isfile(config.JQ_DB):
        return False
    if config.SOURCE == "archive":
        return True
    from . import bbg                                     # auto: BloombergDB is the base; the archive only where there is none
    return not bbg.available()


def _jq():
    """A DuckDB cursor for this thread (cursors share one read-only connection)."""
    global _jq_root
    cur = getattr(_local, "jq", None)
    if cur is None:
        import duckdb
        with _jq_lock:
            if _jq_root is None:
                _jq_root = duckdb.connect(config.JQ_DB, read_only=True)
        cur = _local.jq = _jq_root.cursor()
    return cur


def jq(sql: str, args: list | tuple = ()) -> list[tuple]:
    return _jq().execute(sql, list(args)).fetchall()


def jq_dicts(sql: str, args: list | tuple = ()) -> list[dict]:
    cur = _jq().execute(sql, list(args))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def iso(v) -> str | None:
    return str(v)[:10] if v is not None else None


def num(v) -> float | None:
    """Archive columns are sometimes text; '' and non-numbers become None."""
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def universe() -> list[dict]:
    """Every listing in the archive's latest master snapshot."""
    rows = jq("""select Code, CoName, CoNameEn, S33Nm, ScaleCat, MktNm, MrgnNm from eq_master
                 where Date = (select max(Date) from eq_master) order by Code""")
    out = []
    for code, jp, en, s33, scale, mkt, mrgn in rows:
        c = str(code)
        if len(c) == 5 and c.endswith("0"):
            c = c[:4]
        out.append(dict(code=c, name=(en or jp or "").strip(), name_jp=(jp or "").strip(), sector=sector_en(s33),
                        size=(scale or "").replace("-", "").strip(), market=MARKET_EN.get(mkt, mkt or ""),
                        margin=MARGIN_EN.get(mrgn, "Not margin-eligible" if mrgn else "")))
    return out


def prices(code: str) -> dict:
    """Daily bars, split-adjusted to the last date held. Returns arrays plus cf, the factor that was applied per date
    (price_adj = price * cf, shares_adj = shares / cf), so share counts from other datasets can be put on the same basis."""
    cols = "Date, O, H, L, C, Vo, Va, AdjFactor"
    by_date = {}
    try:                                           # the Parquet lake goes back to 2008; the table starts in 2016 for most names
        for r in jq(f"select {cols} from v_prices_daily_full where Code = ?", [code + "0"]):
            by_date[r[0]] = r
    except Exception:  # noqa: BLE001  the view needs the lake files; the table alone still works
        pass
    for r in jq(f"select {cols} from eq_prices_daily where Code = ?", [code + "0"]):
        by_date[r[0]] = r
    rows = [by_date[k] for k in sorted(by_date)]
    n = len(rows)
    cf = [1.0] * n
    f = 1.0
    for i in range(n - 1, -1, -1):                 # cf[i] = product of the adjustment factors on later dates
        cf[i] = f
        a = num(rows[i][7])
        if a and a > 0:
            f *= a
    d, o, h, lo, c, v, va = [], [], [], [], [], [], []
    for i, r in enumerate(rows):
        k = cf[i]
        d.append(iso(r[0]))
        for arr, x in ((o, r[1]), (h, r[2]), (lo, r[3]), (c, r[4])):
            x = num(x)
            arr.append(round(x * k, 4) if x is not None else None)
        x = num(r[5])
        v.append(round(x / k) if x is not None else None)
        va.append(num(r[6]))
    out = dict(d=d, o=o, h=h, l=lo, c=c, v=v, va=va, cf=cf, src="J-Quants archive")
    return _extend_with_bbg(code, out)


def topix() -> dict:
    rows = jq("select Date, C from idx_topix where C is not null order by Date")
    return {iso(r[0]): float(r[1]) for r in rows}


# ── BloombergDB: prices after the archive ends ───────────────────────────────────────────────────────
def bbg_last() -> str | None:
    """Last price date in BloombergDB, or None when it cannot be imported."""
    return bbg.last() if bbg.available() else None


def splice(base: dict, tail: list[tuple]) -> dict:
    """Append bars dated after the end of base. tail = [(date, o, h, l, c, v)], adjusted to its own last date. When the
    two closes differ on the last common date (a split after base ends), base is rescaled onto the tail's basis so the
    whole series, and cf, stay on the basis of the last date held."""
    if not tail or not base["d"]:
        return base
    last = base["d"][-1]
    new = [t for t in tail if t[0] > last]
    if not new:
        return base
    common = [t for t in tail if t[0] == last and t[4]]
    if common and base["c"][-1]:
        k = common[0][4] / base["c"][-1]
        if abs(k - 1) > 1e-6:
            for key in ("o", "h", "l", "c"):
                base[key] = [round(x * k, 4) if x is not None else None for x in base[key]]
            base["v"] = [round(x / k) if x is not None else None for x in base["v"]]
            base["cf"] = [x * k for x in base["cf"]]
    for t in new:
        base["d"].append(t[0])
        for key, x in (("o", t[1]), ("h", t[2]), ("l", t[3]), ("c", t[4])):
            base[key].append(x)
        base["v"].append(t[5])
        base["va"].append(round(t[4] * t[5]) if t[4] is not None and t[5] is not None else None)
        base["cf"].append(1.0)
    base["src"] += f" to {last}, then BloombergDB"
    return base


def _extend_with_bbg(code: str, base: dict) -> dict:
    last = bbg_last()
    if not last or not base["d"] or last <= base["d"][-1]:
        return base
    try:
        t = bbg.prices(code, start=base["d"][-1])
        return splice(base, list(zip(t["d"], t["o"], t["h"], t["l"], t["c"], t["v"])))
    except Exception:  # noqa: BLE001  the archive alone is still a valid answer
        return base


# ── EDINET annual reports ────────────────────────────────────────────────────────────────────────────
def _edinet():
    c = getattr(_local, "edinet", None)
    if c is None:
        c = _local.edinet = sqlite3.connect("file:" + config.EDINET_DB.replace("\\", "/") + "?mode=ro", uri=True, timeout=30)
    return c


def edinet_docs(code: str) -> list[tuple]:
    """[(doc_id, period end)] oldest first."""
    if not os.path.isfile(config.EDINET_DB):
        return []
    return _edinet().execute("""select d.doc_id, d.filing_date from documents d join company_master m on m.edinet_code = d.edinet_code
                                where m.security_code = ? order by d.filing_date""", (code,)).fetchall()


def edinet_facts(doc_ids: list[int]) -> list[tuple]:
    """[(doc_id, element_id, context_id, value)] for short values only (text blocks are skipped)."""
    if not doc_ids:
        return []
    marks = ",".join("?" * len(doc_ids))
    return _edinet().execute(f"select doc_id, element_id, context_id, value from facts where doc_id in ({marks}) and length(value) < 40",
                             doc_ids).fetchall()


def edinet_last() -> str | None:
    if not os.path.isfile(config.EDINET_DB):
        return None
    return _edinet().execute("select max(filing_date) from documents").fetchone()[0]


# ── TDnet ────────────────────────────────────────────────────────────────────────────────────────────
def _tdnet():
    c = getattr(_local, "tdnet", None)
    if c is None:
        c = _local.tdnet = sqlite3.connect("file:" + config.TDNET_DB.replace("\\", "/") + "?mode=ro", uri=True, timeout=30)
    return c


def disclosures(code: str, limit: int = 800) -> list[dict]:
    if not os.path.isfile(config.TDNET_DB):
        return []
    rows = _tdnet().execute("""select d.disc_date, d.disc_time, d.title, d.disc_no, d.docs, c.event_type, c.subtype, c.lang, c.is_correction
                               from disclosure d left join classify c on c.disc_no = d.disc_no
                               where d.code = ? and d.disc_status != 'delete'
                               order by d.disc_date desc, d.disc_time desc limit ?""", (code, limit)).fetchall()
    return [dict(d=r[0], t=(r[1] or "")[:5], title=re.sub(r"\s+", " ", r[2] or "").strip(), no=r[3], docs=r[4] or "",
                 type=r[5] or "other", sub=r[6] or "", lang=r[7] or "ja", corr=int(r[8] or 0)) for r in rows]


def tdnet_last() -> str | None:
    if not os.path.isfile(config.TDNET_DB):
        return None
    return _tdnet().execute("select max(disc_date) from disclosure").fetchone()[0]
