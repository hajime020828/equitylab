"""Every path and setting. Each can be overridden with an environment variable of the same name prefixed EQUITYLAB_."""
from __future__ import annotations

import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                         # the repository: web\, ref\, bloomberg\, data\


def _p(name: str, default: str) -> str:
    return os.environ.get("EQUITYLAB_" + name) or default


# Where prices and financials come from.
#   auto     BloombergDB when it can be opened, otherwise the J-Quants archive
#   archive  the J-Quants archive (prices are extended with BloombergDB when it holds later dates)
#   bbg      BloombergDB only (the office: no archive there)
SOURCE = _p("SOURCE", "auto").lower()
DB_MODULE = _p("DB_MODULE", "bloombergdb")                           # module with the BloombergDB public functions, or an adapter
DB_PATH = _p("DB_PATH", "")                                          # directory to import DB_MODULE from, when it is not installed
DB_ROOT = _p("DB_ROOT", "")                                          # the database's data folder; empty = ask DB_MODULE
DB_REF = _p("DB_REF", "")                                            # its reference CSVs; empty = DB_ROOT\ref
FACTOR_DIR = _p("FACTOR_DIR", r"C:\jpfactor\out\bundle")              # the factor model bundle baskets are measured with
REF = _p("REF", os.path.join(ROOT, "ref"))                           # files shipped with the app: TSE-33 sector seed, themes

# read-only inputs that already exist on this machine
JQ_DB = _p("JQ_DB", r"C:\JQuantsAPI\data\jquants.duckdb")            # J-Quants archive (frozen 2026-11-24)
EDINET_DB = _p("EDINET_DB", r"C:\Users\hajim\EDINET\edinet_full_data.db")
TDNET_DB = _p("TDNET_DB", r"C:\JQuantsAPI\TDnet\tdnet_store.db")
CALENDAR_REPO = _p("CALENDAR_REPO", r"C:\MarketCalendar")            # the market-calendar repository: published dates re-read weekly; without it, ref\calendar.csv
HOLIDAYS_DB = _p("HOLIDAYS_DB", r"C:\Calendar\holidays.db")          # the holiday watch (overseas exchange closures); without it, ref\holidays.csv

# written by EquityLab
DATA = _p("DATA", os.path.join(ROOT, "data"))
STORE = _p("STORE", os.path.join(DATA, "collected.db"))               # collected public data
RAW = _p("RAW", os.path.join(DATA, "raw"))                           # every downloaded file, unmodified

# collectors: one request at a time, this many seconds apart
DELAY = float(_p("DELAY", "2.0"))
UA = _p("UA", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# folders of basket files (code,shares,weight,name) read besides the basket library (data\\baskets.db), which wins a name
BASKETS = [x for x in _p("BASKETS", r"C:\BloombergDB\baskets").split(";") if x]
BASKET_STORE = _p("BASKET_STORE", os.path.join(DATA, "baskets.db"))   # the basket library: every saved basket and its versions
BASKET_IMPORT = os.path.join(DATA, "baskets")                         # CSV files dropped here are taken into the library at start
WEB = os.path.join(ROOT, "web")
BROWSER = _p("BROWSER", "")                                          # Edge or Chrome for the PDF report; empty = look in the usual places
