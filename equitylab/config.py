"""Paths. Every one can be overridden with an environment variable of the same name prefixed EQUITYLAB_
(the older STOCKLAB_ prefix still works)."""
from __future__ import annotations

import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                         # the repository: web\, ref\, bloomberg\, data\


def _p(name: str, default: str) -> str:
    return os.environ.get("EQUITYLAB_" + name) or os.environ.get("STOCKLAB_" + name) or default


# Where prices and financials come from.
#   auto     BloombergDB when it can be opened, otherwise the J-Quants archive
#   archive  the J-Quants archive (prices are extended with BloombergDB when it holds later dates)
#   bbg      BloombergDB only (the office: no archive there)
SOURCE = _p("SOURCE", "auto").lower()
DB_MODULE = _p("DB_MODULE", "bloombergdb")                           # module with the BloombergDB public functions, or an adapter
DB_PATH = _p("DB_PATH", "")                                          # directory to import DB_MODULE from, when it is not installed
REF = _p("REF", os.path.join(ROOT, "ref"))                           # TSE-33 sector seed file (used with BloombergDB)

# read-only inputs that already exist on this machine
JQ_DB = _p("JQ_DB", r"C:\JQuantsAPI\data\jquants.duckdb")            # J-Quants archive (frozen 2026-11-24)
EDINET_DB = _p("EDINET_DB", r"C:\Users\hajim\EDINET\edinet_full_data.db")
TDNET_DB = _p("TDNET_DB", r"C:\JQuantsAPI\TDnet\tdnet_store.db")

# written by StockLab
DATA = _p("DATA", os.path.join(ROOT, "data"))
STORE = _p("STORE", os.path.join(DATA, "collected.db"))               # collected public data
RAW = _p("RAW", os.path.join(DATA, "raw"))                           # every downloaded file, unmodified

# collectors: one request at a time, this many seconds apart
DELAY = float(_p("DELAY", "2.0"))
UA = _p("UA", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# folders of basket files (code,shares,weight,name) read besides the basket library (data\\baskets.db), which wins a name
BASKETS = [x for x in (os.environ.get("EQUITYLAB_BASKETS") or os.environ.get("STOCKLAB_BASKETS") or r"C:\BloombergDB\baskets").split(";") if x]
BASKET_STORE = _p("BASKET_STORE", os.path.join(DATA, "baskets.db"))   # the basket library: every saved basket and its versions
BASKET_IMPORT = os.path.join(DATA, "baskets")                         # CSV files dropped here are taken into the library at start
WEB = os.path.join(ROOT, "web")
