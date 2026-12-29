"""EquityLab's own database: public supply-and-demand data collected by collect.py (SQLite, standard library).

Codes are the 4-character form (7203, 285A). Dates are ISO text. Share counts and yen are stored as published
(not split-adjusted); adjustment happens when a stock is read (stock.py).
"""
from __future__ import annotations

import os
import sqlite3
import threading

from . import config
SCHEMA = """
CREATE TABLE IF NOT EXISTS short_pos (          -- JPX "Information on Outstanding Short Positions" (0.5% or more)
  disc_date TEXT NOT NULL, calc_date TEXT NOT NULL, code TEXT NOT NULL,
  seller TEXT NOT NULL, seller_addr TEXT, dic_name TEXT, fund TEXT NOT NULL DEFAULT '',
  ratio REAL, shares REAL, units REAL, prev_date TEXT, prev_ratio REAL, notes TEXT,
  PRIMARY KEY (disc_date, calc_date, code, seller, fund)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_short_code ON short_pos(code, calc_date);

CREATE TABLE IF NOT EXISTS margin (             -- JPX "Outstanding margin trading by issue" (daily PDF), shares
  date TEXT NOT NULL, code TEXT NOT NULL,
  short REAL, long REAL, short_neg REAL, short_std REAL, long_neg REAL, long_std REAL,
  short_val REAL, long_val REAL,
  PRIMARY KEY (date, code)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_margin_code ON margin(code, date);

CREATE TABLE IF NOT EXISTS jsf_balance (        -- Japan Securities Finance: loan-trading balances, TSE rows only
  date TEXT NOT NULL, code TEXT NOT NULL, status TEXT,       -- status: prelim | final
  loan_new REAL, loan_ret REAL, loan_out REAL, stock_new REAL, stock_ret REAL, stock_out REAL, net REAL,
  PRIMARY KEY (date, code)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_jsfb_code ON jsf_balance(code, date);

CREATE TABLE IF NOT EXISTS jsf_fee (            -- stock-lending fee ("gyaku-hibu"), TSE rows only
  date TEXT NOT NULL, code TEXT NOT NULL, settle_date TEXT,
  excess REAL, max_rate REAL, rate REAL, days REAL, prev_rate REAL, note TEXT, restriction TEXT,
  PRIMARY KEY (date, code)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_jsff_code ON jsf_fee(code, date);

CREATE TABLE IF NOT EXISTS flag (               -- snapshots of "who is on which list today"
  snap_date TEXT NOT NULL, kind TEXT NOT NULL,   -- kind: daily_pub | margin_reg | jsf_restrict
  code TEXT NOT NULL, since TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '', basis TEXT,
  PRIMARY KEY (snap_date, kind, code, since, detail)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_flag_code ON flag(code, kind, snap_date);

CREATE TABLE IF NOT EXISTS fetch_log (
  id INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  source TEXT NOT NULL, key TEXT NOT NULL, url TEXT, status TEXT NOT NULL, rows INTEGER, bytes INTEGER, note TEXT
);
CREATE INDEX IF NOT EXISTS ix_log_src ON fetch_log(source, key);
"""

_local = threading.local()
_ready = False                                  # the schema is checked once per process, not once per thread
_ver_con: sqlite3.Connection | None = None
_ver_lock = threading.Lock()


def con() -> sqlite3.Connection:
    """One connection per thread."""
    global _ready
    c = getattr(_local, "con", None)
    if c is None:
        os.makedirs(os.path.dirname(config.STORE), exist_ok=True)
        c = sqlite3.connect(config.STORE, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        if not _ready:
            c.executescript(SCHEMA)
            _ready = True
        _local.con = c
    return c


def upsert(table: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    cols = list(rows[0].keys())
    sql = f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
    c = con()
    with c:
        c.executemany(sql, [[r.get(k) for k in cols] for r in rows])
    return len(rows)


def log(source: str, key: str, status: str, url: str = "", rows: int | None = None, nbytes: int | None = None, note: str = ""):
    c = con()
    with c:
        c.execute("INSERT INTO fetch_log (source, key, url, status, rows, bytes, note) VALUES (?,?,?,?,?,?,?)",
                  (source, key, url, status, rows, nbytes, note))


def done(source: str, key: str) -> bool:
    """True when this file was already fetched and parsed successfully."""
    return con().execute("SELECT 1 FROM fetch_log WHERE source=? AND key=? AND status='ok' LIMIT 1", (source, key)).fetchone() is not None


def q(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    return con().execute(sql, args).fetchall()


def version() -> int:
    """A number that changes when another process (collect.py) commits to the database. Much cheaper than last_dates()."""
    global _ver_con
    with _ver_lock:
        if _ver_con is None:
            con()                                # creates the file and the schema when they do not exist yet
            _ver_con = sqlite3.connect(config.STORE, timeout=30, check_same_thread=False)
        return _ver_con.execute("PRAGMA data_version").fetchone()[0]


def last_dates() -> dict:
    """Latest date held per table (None when empty)."""
    c = con()
    out = {}
    for t, col in (("short_pos", "disc_date"), ("margin", "date"), ("jsf_balance", "date"), ("jsf_fee", "date")):
        r = c.execute(f"SELECT max({col}), count(*) FROM {t}").fetchone()
        out[t] = dict(last=r[0], rows=r[1])
    for kind in ("daily_pub", "margin_reg", "jsf_restrict"):
        r = c.execute("SELECT max(snap_date), count(*) FROM flag WHERE kind=?", (kind,)).fetchone()
        out[kind] = dict(last=r[0], rows=r[1])
    return out
