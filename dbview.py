r"""What the database holds, for the Data page: every dataset with its columns, size, dates and how full each column is.

  overview()                  → dict(root, published, datasets=[…], tables=[…], series=[…], ref_fields=[…], runs=[…], app=[…], factors=[…])
  sample(dataset, key, n=60)  → dict(columns, rows)      the latest rows of one security or series, or of the dataset
  by_date(dataset, n=120)     → dict(dates, rows)        rows per day, to see a missing day

Read-only. It looks at BloombergDB's own files (Parquet through DuckDB, meta.sqlite), which the rest of EquityLab reaches
only through the module's functions: this page is for checking the data, not a second way to read it.
"""
from __future__ import annotations

import glob
import os
import re
import sqlite3
import threading
import time

import bbg as B

# the column that dates a row, and the one that names what the row is about
DATE_COL = dict(prices_daily="date", facts_long="obs_date", corporate_actions="ex_date", series_daily="obs_date", adr_daily="date", preclose="date",
                estimates="date", fundamentals="period_end", events="event_date")
KEY_COL = dict(series_daily="series_id")
ABOUT = dict(prices_daily="Daily prices of every listing: OHLC, unadjusted close, volume, turnover, VWAP",
             facts_long="Monthly facts through time: market capitalisation, shares outstanding",
             corporate_actions="Splits and consolidations with their factor",
             series_daily="Indices, sector indices, currencies, yields, volatility, commodities: one value a day",
             adr_daily="Japanese ADRs in the US, daily", preclose="Price just before the closing auction and the auction itself",
             estimates="Consensus estimates, weekly: EPS, sales, target price, rating (1BF, 2BF, 1FQ)",
             fundamentals="Quarterly results with their announcement date", events="Earnings announcements with the EPS expected, dividends, buybacks")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_state: dict = dict(key=None, out=None)
_lock = threading.Lock()


def _store():
    B.mod()
    from bloombergdb import store        # the page needs the files themselves; without this module there is nothing to show
    return store


def _con():
    import duckdb
    return duckdb.connect()


def _src(store, ds: str) -> str:
    return f"read_parquet('{store.dataset_glob(ds)}', union_by_name=true)"


def _datasets(store) -> list[dict]:
    con, out = _con(), []
    for ds in store.DATASETS:
        try:
            files = glob.glob(store.dataset_glob(ds), recursive=True)
            if not files:
                out.append(dict(name=ds, about=ABOUT.get(ds, ""), rows=0, columns=[], files=0))
                continue
            src = _src(store, ds)
            cols = [(c[0], c[1]) for c in con.execute(f"describe select * from {src}").fetchall()]
            d, k = DATE_COL.get(ds), KEY_COL.get(ds, "ticker")
            sel = ["count(*)"] + [f'count("{c}")' for c, _ in cols]
            if d:
                sel += [f'min("{d}")', f'max("{d}")', f'count(distinct "{d}")']
            sel += [f'count(distinct "{k}")'] if any(c == k for c, _ in cols) else ["null"]
            sel += ['max(ingest_ts)'] if any(c == "ingest_ts" for c, _ in cols) else ["null"]
            r = con.execute(f"select {', '.join(sel)} from {src}").fetchone()
            n, m = r[0], len(cols)
            latest = None
            if d and r[m + 2]:                                   # how many of the keys have a row on the last date
                latest = con.execute(f'select count(distinct "{k}") from {src} where "{d}" = ?', [r[m + 2]]).fetchone()[0] if r[-2] else None
            out.append(dict(name=ds, about=ABOUT.get(ds, ""), rows=n, files=len(files), bytes=sum(os.path.getsize(f) for f in files),
                            date_col=d, first=str(r[m + 1])[:10] if d and r[m + 1] else None, last=str(r[m + 2])[:10] if d and r[m + 2] else None,
                            days=r[m + 3] if d else None, key_col=k if r[-2] is not None else None, keys=r[-2], keys_last=latest, ingested=str(r[-1])[:19] if r[-1] else None,
                            columns=[dict(name=c, type=t, filled=round(r[1 + i] / n, 4) if n else None) for i, (c, t) in enumerate(cols)]))
        except Exception as e:  # noqa: BLE001  one unreadable dataset does not hide the others
            out.append(dict(name=ds, about=ABOUT.get(ds, ""), error=f"{type(e).__name__}: {e}"[:200], rows=None, columns=[]))
    return out


def _meta(store) -> sqlite3.Connection:
    db = sqlite3.connect("file:" + os.path.join(os.path.dirname(store.manifest_path()), "meta.sqlite").replace("\\", "/") + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _factors() -> list[dict]:
    import factors
    return [dict(key=k, name=n, parts=[dict(field=p, sign=s, text=t, source=factors.SOURCE.get(p, "")) for p, s, t in parts]) for k, n, parts in factors.FACTORS]


def overview() -> dict:
    store = _store()
    man = store.read_manifest() or {}
    key = (man.get("run_id"), man.get("published_at"), int(time.time() // 600))
    with _lock:
        if _state["key"] == key:
            return _state["out"]
    out = dict(root=os.path.dirname(store.manifest_path()), published=man.get("published_at"), run=man.get("run_id"), datasets=_datasets(store))
    con = _con()
    try:
        db = _meta(store)
        tabs = [r[0] for r in db.execute("select name from sqlite_master where type = 'table' and name not like 'sqlite_%' order by name")]
        out["tables"] = [dict(name=t, rows=db.execute(f'select count(*) from "{t}"').fetchone()[0], columns=[r[1] for r in db.execute(f'pragma table_info("{t}")')]) for t in tabs]
        master = {r["series_id"]: dict(r) for r in db.execute("select * from series_master")} if "series_master" in tabs else {}
        got = {r[0]: r[1:] for r in con.execute(f"select series_id, count(*), min(obs_date), max(obs_date) from {_src(store, 'series_daily')} group by 1").fetchall()}
        out["series"] = sorted((dict(id=s, group=(master.get(s) or {}).get("grp") or "", n=v[0], first=str(v[1])[:10], last=str(v[2])[:10]) for s, v in got.items()), key=lambda x: (x["group"], x["id"]))
        out["series_missing"] = sorted(s for s in master if s not in got)
        if "ref_facts" in tabs:
            out["ref_fields"] = [dict(field=r[0], n=r[1], last=str(r[2])[:10] if r[2] else None, kind="number" if r[3] else "text")
                                 for r in db.execute("select field, count(distinct ticker), max(as_of), sum(value_num is not null) from ref_facts group by field order by field")]
        if "load_runs" in tabs:
            out["runs"] = [dict(r) for r in db.execute("select run_at, phase, target, attempted, ok, errors, elapsed_s from load_runs order by id desc limit 25")]
        if "securities" in tabs:
            out["securities"] = [dict(segment=r[0] or "–", active=r[1], n=r[2]) for r in db.execute("select segment, active, count(*) from securities group by 1, 2 order by 3 desc")]
        if "index_membership" in tabs:
            out["members"] = [dict(index=r[0], n=r[1]) for r in db.execute("select index_id, count(*) from index_membership where valid_to is null group by 1 order by 1")]
        facts = con.execute(f"select field, count(*), count(distinct ticker), min(obs_date), max(obs_date) from {_src(store, 'facts_long')} group by 1 order by 1").fetchall()
        out["facts"] = [dict(field=r[0], rows=r[1], n=r[2], first=str(r[3])[:10], last=str(r[4])[:10]) for r in facts]
        ev = con.execute(f"select event_type, count(*), count(distinct ticker), min(event_date), max(event_date) from {_src(store, 'events')} group by 1 order by 1").fetchall()
        out["events"] = [dict(type=r[0], rows=r[1], n=r[2], first=str(r[3])[:10], last=str(r[4])[:10]) for r in ev]
        es = con.execute(f"select fperiod, count(*), count(distinct ticker), min(date), max(date) from {_src(store, 'estimates')} group by 1 order by 1").fetchall()
        out["estimates"] = [dict(fperiod=r[0], rows=r[1], n=r[2], first=str(r[3])[:10], last=str(r[4])[:10]) for r in es]
        db.close()
    except Exception as e:  # noqa: BLE001
        out["meta_error"] = f"{type(e).__name__}: {e}"[:200]
    out["app"] = _app()
    try:
        out["factors"] = _factors()
    except Exception:  # noqa: BLE001
        out["factors"] = []
    with _lock:
        _state.update(key=key, out=out)
    return out


def _app() -> list[dict]:
    """EquityLab's own files: what it keeps besides the database."""
    import config
    here = os.path.dirname(os.path.abspath(__file__))
    rows = []
    for label, path, what in (("Screener table and price panel", os.path.join(config.DATA, "cache", "screen.pkl"), "rebuilt when the database changes"),
                              ("Collected public files", os.path.join(config.DATA, "stocklab.db"), "margin balances, JSF, exchange lists (collect.py; not used in BloombergDB mode)"),
                              ("Factor scores by day", os.path.join(config.DATA, "factors.db"), "one row a company, a universe and a day, written when the Factors page is built"),
                              ("Basket library", os.path.join(here, "basket", "data", "basketlab.db"), "the baskets saved on the Baskets page, every version"),
                              ("Basket price panel", os.path.join(here, "basket", "cache", "panel.pkl"), "rebuilt when the database changes"),
                              ("Bloomberg data wanted", os.path.join(here, "bloomberg", "wanted.json"), "series and fields to add next, to be probed on a terminal")):
        ok = os.path.isfile(path)
        rows.append(dict(name=label, path=path, what=what, exists=ok, bytes=os.path.getsize(path) if ok else None,
                         modified=time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(path))) if ok else None))
    return rows


def sample(dataset: str, key: str = "", n: int = 60) -> dict:
    store = _store()
    if dataset not in store.DATASETS:
        raise ValueError("unknown dataset")
    n = max(1, min(int(n), 500))
    con, src = _con(), _src(store, dataset)
    cols = [c[0] for c in con.execute(f"describe select * from {src}").fetchall()]
    d, k = DATE_COL.get(dataset), KEY_COL.get(dataset, "ticker")
    order = f' order by "{d}" desc' if d in cols else ""
    key = key.strip()
    if key and k in cols:
        if k == "ticker" and re.match(r"^[0-9][0-9A-Za-z]{3}$", key):
            key = B.tk(key.upper())
        rows = con.execute(f'select * from {src} where "{k}" = ?{order} limit {n}', [key]).fetchall()
    else:
        rows = con.execute(f"select * from {src}{order} limit {n}").fetchall()
    return dict(dataset=dataset, key=key, key_col=k if k in cols else None, columns=cols, rows=[[v if isinstance(v, (int, float, str, type(None))) else str(v) for v in r] for r in rows])


def by_date(dataset: str, n: int = 120) -> dict:
    store = _store()
    d = DATE_COL.get(dataset)
    if dataset not in store.DATASETS or not d:
        raise ValueError("unknown dataset")
    rows = _con().execute(f'select "{d}", count(*) from {_src(store, dataset)} group by 1 order by 1 desc limit {max(5, min(int(n), 1500))}').fetchall()[::-1]
    return dict(dataset=dataset, dates=[str(r[0])[:10] for r in rows], rows=[r[1] for r in rows])
