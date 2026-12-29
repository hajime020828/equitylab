# EquityLab — data contract (what the database must look like)

Written 2026-12-01. Hand this file to whoever (person or AI) installs EquityLab on a machine whose database is not identical to the one it was developed on. It states exactly what EquityLab reads, in what shape and units, what it does with it, and how to check and adapt.

- **This document** = the interface: functions, columns, key formats, units. "Does EquityLab understand what the database returns?"
- `docs\DB_REQUIREMENTS.md` = coverage and depth: how many names, how much history, which fields. "Is the data good enough?" Checked by `tools\db_audit.py`.
- `docs\GLOSSARY_EN.md` = terminology and units on screen.

The office database has been modified relative to the development machine, and no factor model has been built at the office. Sections 7 and 6 deal with those two facts.

## 1. Quick start on a new machine

```powershell
cd C:\EquityLab
python tools\check_contract.py      # interface check → out\contract_check.md   (this document)
python tools\db_audit.py            # coverage check  → out\db_audit.md         (DB_REQUIREMENTS.md)
python tests\basket_smoke.py               # numerical self-checks, must end with OK
python -m equitylab.server                    # http://127.0.0.1:8791/basket/
```

`check_contract.py` is read-only and needs no Bloomberg terminal. If it prints `READY`, EquityLab runs. Each `FAIL` names the function and the property that is wrong; fix it by the route in section 7. `WARN` lines are optional inputs: EquityLab runs without them, with the stated loss.

## 2. Architecture

```
Bloomberg terminal ──(ingest, outside EquityLab)──▶ BloombergDB  (Parquet + DuckDB + meta.sqlite)
                                                        │  public Python functions only
JPX files (TOPIX weights, optional master) ─▶ <data root>\ref\*.csv
jpfactor (separate project) ─▶ factor bundle directory        (optional)
                                                        ▼
                         engine._build_raw()  ── the ONLY place that reads the database
                                                        ▼
              in-memory panel (T days × N names) + cache\panel.pkl
                                                        ▼
        engine.analyze / extras (scenarios, hedge, trades, optimizer) / factor.py
                                                        ▼
                 server.py (stdlib HTTP) ─▶ browser UI, report PDF
```

- EquityLab never connects to Bloomberg and never writes to the database. It reads once at start-up and keeps everything in memory; the stock panel alone reads one name's history on demand (section 4.7c).
- It never touches the storage schema (no SQL, no Parquet paths). Everything goes through the public functions of one Python module (7 at start-up, 4 more read per name for the stock panel), plus 2–3 CSV files.
- Python packages used by EquityLab itself: `numpy`, `pandas` (and `pyarrow` only to read the factor bundle). No web framework, no build step, no CDN.

## 3. The interface at a glance

All calls are made in `engine._build_raw()` except where noted. Rows 7c–7g are read for one name at a time in `engine.stock_extra()` / `engine.sector_index()` when its stock panel is opened; they are not part of the start-up load or the cache. Module: `bloombergdb` by default (see section 7 to substitute).

| # | Call | Needed | Used for |
|---|---|---|---|
| 1 | `get_universe()` | required | list of names: ticker, code, English and Japanese name, market segment |
| 2 | `scan_panel(tickers, "close", adjust=True)` | required | daily split-adjusted close → returns, volatility, beta, risk, performance |
| 3 | `scan_panel(tickers, "turnover")` | required | daily traded value → ADV, %ADV, days to complete, cost |
| 4 | `get_series(ids)` | required for `TPX Index` | benchmark index levels; scenario drivers |
| 5 | `get_point(tickers, field)` | `CUR_MKT_CAP` required, others optional | market cap, bid / ask, P/B, P/E, dividend yield, Bloomberg sector |
| 6 | `fundamental_factors()` | optional | ROE; fallback for P/B and P/E |
| 7 | `get_index_members("TPX Index")` | optional | TOPIX membership when no weight file exists |
| 7b | `get_events(None, "earnings", start=<first price date>)` | optional | earnings announcement marks and the reaction table in the stock panel |
| 7c | `get_prices([ticker], start=<first price date>, adjust=True)` | optional | stock panel: daily bars and volume |
| 7d | `get_fundamentals([ticker])` | optional | stock panel: quarterly results |
| 7e | `get_estimates([ticker], fperiod="1BF" / "2BF")` | optional | stock panel: consensus and revisions |
| 7f | `get_events([ticker], "dividend" / "buyback")` | optional | stock panel: dividends and buybacks |
| 7g | `get_series([<sector index id>])` | optional | stock panel: official TOPIX-33 sector index |
| 7h | `fundamental_factors(asof=<date>)` (in `ideas.py`) | optional | Ideas tab: P/B, P/E and ROE as known on past dates, for the record of the value and quality rules. Without it those cards show no record |
| 7i | `get_estimates(None, "1BF", ["best_eps"])` (in `ideas.py`) | optional | Ideas tab: estimate upgrades. Without it the card is not listed |
| 7j | `get_events(None, "buyback", start=<one year before the first price date>)` (in `ideas.py`) | optional | Ideas tab: active repurchasers. Without it the card is not listed |
| 8 | `status()` (in `engine.load`) | required | cache key |
| 9 | `config.data_root()` (in `engine.data_root`) | required | where `ref\` and the shared `baskets\` live |

Files: `<data root>\ref\topixweight_YYYYMMDD.csv` (required), `<data root>\ref\jpx_master_YYYYMMDD.csv` (optional), `<data root>\..\baskets\*.csv` (optional), factor bundle directory (optional).

## 4. Function contracts

Keys: a **ticker** is the Bloomberg form `NNNN JT Equity` (4 characters, digits or digit+letter such as `285A`). A **code** is the 4-character part (`7203`). Dates are ISO `YYYY-MM-DD`; anything whose `str(x)[:10]` is that form is accepted (string, `date`, `Timestamp`).

### 4.1 `get_universe() -> DataFrame`

| Column | Type | Required | Meaning |
|---|---|---|---|
| `ticker` | str, unique | yes | `7203 JT Equity` |
| `sec_code` | str | yes | `7203`. If null, EquityLab takes the part of the ticker before the first space |
| `name` | str | yes | English name (shown on screen and in the report) |
| `segment` | str | yes | `Prime` / `Standard` / `Growth` (TSE market segment). Other values are shown as-is; null becomes `Unknown` |
| `name_jp` | str | no | Japanese name, used only so the search box matches Japanese input |

Other columns are ignored. Default arguments must return **active listings only**. Names with no price in the last 10 business days are dropped from analysis.

### 4.2 `scan_panel(tickers, "close", adjust=True) -> DataFrame`

- Rows = trading dates ascending, no duplicates. Columns = tickers (a subset of the request is fine; tickers with no data may be absent). Values = close in JPY, float, `NaN` where there is no price.
- **`adjust=True` must return split-adjusted prices** (adjusted for splits / consolidations, not for dividends). An unadjusted series produces a fake ±50% return on the split date and corrupts volatility, beta, risk and performance for that name.
- The set and order of rows defines EquityLab's calendar: every other series is aligned to these dates.
- **At least 252 rows.** Risk, scenarios, hedge ratios and the optimizer use the last 250 daily returns; the 1Y performance window needs 253 rows. More history only lengthens the "All" performance window.
- Called once with the full universe (about 3,700 tickers). It took 1.8 s on the development machine.

### 4.3 `scan_panel(tickers, "turnover") -> DataFrame`

- Same shape rules. Values = **traded value in JPY for the day** (price × volume), not share volume, not thousands or millions of yen.
- Used as: `ADV = mean of the last 20 rows`. Check: Toyota (7203) should average roughly ¥50–150bn a day.
- `adjust` is not passed (traded value is split-invariant).

### 4.4 `get_series(ids) -> DataFrame`

Long format, one row per observation:

| Column | Type | Meaning |
|---|---|---|
| `series_id` | str | exactly the id that was requested, e.g. `TPX Index` |
| `obs_date` | date-like | observation date |
| `value` | float | level |

Requested ids, in two calls:

| id | Needed | Use | Unit |
|---|---|---|---|
| `TPX Index` | required | TOPIX benchmark; scenario driver; hedge instrument | index points |
| `TPXDDVD Index` | optional | "TOPIX Total Return" benchmark | index points |
| `NKY Index` | optional | Nikkei 225 benchmark; hedge instrument | index points |
| `NKYTR Index` | optional | Nikkei 225 Total Return benchmark | index points |
| `MXJP Index` | optional | MSCI Japan benchmark | index points |
| `TSEREIT Index` | optional | TSE REIT benchmark | index points |
| `USDJPY Curncy` | optional | scenario driver | yen per dollar |
| `GTJPY10Y Govt` | optional | scenario driver | **yield in percent** (2.73 = 2.73%) |
| `SPX Index`, `NDX Index` | optional | scenario drivers (previous US session) | index points |
| `CL1 Comdty` | optional | scenario driver (previous US session) | USD per barrel |

- An id that is absent is simply not offered (that benchmark or scenario row disappears). If `TPX Index` is absent, TOPIX is synthesised from constituents and weights.
- Index series are re-indexed to the price calendar and forward-filled. Driver series are **not** forward-filled: days without an observation are left out of the regression.
- If the office database names series differently, map them in the adapter (section 7) or edit `engine.INDEX_BENCH` and `extras.MACRO`.

### 4.5 `get_point(tickers, field) -> dict`

Returns `{ticker: value}`; tickers without a value may be missing or `None`. Latest known value (no `asof` is passed).

| Field | Needed | Type and unit | Use | If missing for a name |
|---|---|---|---|---|
| `CUR_MKT_CAP` | required | float, **JPY** (Toyota ≈ 4.2e13) | size, cap weighting, market-segment benchmarks, simple size factor | name is left out of those |
| `PX_BID`, `PX_ASK` | optional | float, JPY, **snapshot taken during continuous trading** (not on a holiday, before the open or after the close: quotes are then several times too wide; check C18) | half spread in the cost estimate | median spread of the basket is used |
| `PX_TO_BOOK_RATIO` | optional | float, × | P/B | falls back to `fundamental_factors().pbr`, else excluded from the average |
| `PE_RATIO` | optional | float, × | P/E | falls back to `fundamental_factors().per` |
| `EQY_DVD_YLD_IND` | optional | float, **percent** (3.45 = 3.45%) | dividend yield | excluded from the average |
| `INDUSTRY_SECTOR` | optional | str (Bloomberg sector, English) | sector of names that have no TSE-33 sector | `Unknown` |

Two unit traps: `CUR_MKT_CAP` comes back from Bloomberg in millions for some request styles — it must be stored in yen. `EQY_DVD_YLD_IND` must be percent, not a fraction.

### 4.6 `fundamental_factors() -> DataFrame`

Columns used: `ticker`, `roe` (**percent**), `pbr`, `per`. One row per ticker (latest known quarter). Everything else is ignored. If the function is missing or returns an empty frame, ROE is blank and the P/B, P/E fallbacks are unavailable; nothing else is affected.

### 4.7 `get_index_members("TPX Index") -> list[str]`

List of tickers. Used only to mark TOPIX membership when a name is in neither weight file. May raise or return an empty list; EquityLab catches it.

### 4.7b `get_events(tickers=None, event_type="earnings", start=...) -> DataFrame`

Columns used: `ticker`, `event_date` (ISO date of the announcement), `subtype` (period label such as `2026:Q1`, shown as-is), `val1` (actual EPS), `val2` (EPS estimate at the announcement; 0 or missing = none), `note` (announcement time `HH:MM`, Tokyo). An announcement at 15:30 or later, or with no time, is assumed to move the price on the next trading day. If the function is missing or raises, the stock panel shows no earnings marks; nothing else is affected.

### 4.7c Per-name history for the stock panel (all optional)

Each call is made for a single ticker when its panel is first opened, and the result is kept until the data reloads. If a function is missing, raises, or returns no rows, that section of the panel is left out and nothing else is affected. Check: `C19`.

- `get_prices([ticker], start=..., adjust=True) -> DataFrame` — columns used: `date`, `open`, `high`, `low`, `close` (JPY, split-adjusted like the close panel of 4.2), `volume` (shares).
- `get_fundamentals([ticker]) -> DataFrame` — one row per quarter. Columns used: `period_end`, `announce_date`, `sales`, `net_income` (**JPY millions**, the quarter alone, not cumulative), `eps`, `ttm_eps` (JPY), `oper_margin`, `roe` (percent).
- `get_estimates([ticker], fperiod="1BF") -> DataFrame` and the same with `"2BF"` — weekly rows. Columns used: `date`, `best_eps` (JPY), `best_sales` (JPY millions), `best_tp` (JPY), `best_rating` (1–5, 5 = buy), `num_rec`, `num_eps`. Revisions compare the latest row with the row 4 and 13 rows earlier, so the rows are assumed to be one week apart.
- `get_events([ticker], "dividend") -> DataFrame` — columns used: `event_date` (announcement), `ref_date` (ex-date), `subtype` (type; `Omitted`, `Cancelled`, `Discontinued` are skipped), `val1` (JPY per share). Rows with an ex-date after the data date are shown as payments ahead.
- `get_events([ticker], "buyback") -> DataFrame` — columns used: `event_date`, `subtype`, `val1` (**JPY millions**), `note` (currency; only `JPY` or empty rows are used).
- `get_series([id])` for the 33 ids in `engine.SECTOR_INDEX` (`TPFISH Index` … `TPSERV Index`): index level. Used as the sector line in the stock panel; without it the line is the sector synthesised from the TOPIX constituents.

### 4.8 `status() -> dict`

Keys used: `daily_latest` (last price date), `daily_rows`, `point_rows`. They form the cache key together with the names and modification times of the reference CSVs. Any stable values that change whenever the data changes will do. If the keys are missing, start the server with `--reload` after every database update.

### 4.9 `config.data_root() -> str`

Directory that contains `ref\`. The shared baskets are read from its sibling `baskets\`. Overrides: env `EQUITYLAB_DB_ROOT` (the root), env `EQUITYLAB_DB_REF` (just the reference directory).

## 5. Reference files

### 5.1 `ref\topixweight_YYYYMMDD.csv` — required

The file JPX publishes monthly ("TOPIX constituents and weights"), unmodified. The newest file by name is used.

- Encoding cp932 (UTF-8 with BOM also accepted). Header row, then one row per constituent. **Only the first six columns are read, by position**: date (`YYYYMMDD`), Japanese name, code, TSE-33 sector (Japanese), weight as text with a percent sign (`0.03%`), size segment (`TOPIX Core30`, `TOPIX Large70`, `TOPIX Mid400`, `TOPIX Small 1`, `TOPIX Small 2`).
- Gives: TOPIX weights, TSE-33 sector and size segment for TOPIX names. Sector names are translated to English by `engine.SECTOR_EN`.
- Weights are published rounded to 0.01%. EquityLab spreads the residual over the names shown as 0.00% in proportion to market cap, then drifts all weights by price from the file's date to the latest price date. Constituent changes after the file's date are not reflected, so keep the file within about 45 days.
- Without this file (and without 5.2), TOPIX weights fall back to plain market-cap weights of the index members: no float adjustment, tracking error of a TOPIX replica is then not zero against the published index.

### 5.2 `ref\jpx_master_YYYYMMDD.csv` — optional, recommended

UTF-8 with BOM (cp932 accepted). Columns by name: `code` (required), `name_jp`, `sector33` (TSE-33, Japanese as JPX writes it), `size`, `index_shares` (float-adjusted number of shares used in the index).

- Gives TSE-33 sectors to **all** listed names. Without it, names outside TOPIX take their sector from the factor bundle's `universe.csv`, then from the seed file shipped with EquityLab (`ref\sector33_seed_*.csv`), and only then from Bloomberg's `INDUSTRY_SECTOR` (ten broad groups such as `Consumer, Cyclical`, not TSE-33). The full priority order and its upkeep are in `docs\MAINTENANCE.md`, section 2.
- If at least 500 names have `index_shares`, TOPIX weights become `index_shares × latest close`, exact and updated daily, and 5.1 is no longer needed for weights.
- Written by `tools\export_jpx_master.py`, which refuses to export `index_shares` when they do not reconcile with the published weights.

### 5.3 Baskets

- **Library** (read / write): EquityLab's own SQLite database `C:\EquityLab\data\baskets.db` (env `EQUITYLAB_BASKET_STORE`). It is not part of the market database and needs nothing from it. See README, "Basket library".
- **Shared folder** (read-only, shown as "BloombergDB"): `<data root>\..\baskets\*.csv`. Header row with a `code` column (aliases `ticker`, `コード`) and at most one quantity column: `shares` (aliases `quantity`, `qty`, `株数`), or `notional` (`jpy`, `金額`; in ¥mn), or `weight` (`ウェイト`). No quantity column or all blank = equal weight. Negative = short. Codes may be `7203`, `72030`, `7203 JT Equity` or `7203.T`. The same layout is accepted by `python -m equitylab.basket.store import`.

## 6. Factor model bundle (optional) — and what to do at the office where none exists

EquityLab does not estimate a factor model. It reads the output ("bundle") of a separate project, `jpfactor`. **Without a bundle EquityLab still runs**; this is what changes:

| Feature | With bundle | Without bundle |
|---|---|---|
| Exposure tab, factor card | all style factors of the model (17 at home) | 9 simple z-scores computed inside EquityLab (size, B/P, E/P, dividend yield, 12-1 momentum, 60d vol, beta, turnover, ROE), standardised within TOPIX |
| Risk tab: factor risk decomposition, top factors by TE, stock-specific risk | shown | not shown (sample-covariance risk is still there) |
| Performance tab: excess-return attribution (style / industry / specific / market) | shown | not shown |
| Report page 3 | full | risk metrics and risk contribution only |
| Everything else: benchmarks, liquidity and cost, scenarios, tail risk, hedge, rebalance, optimizer, long-short spread | unaffected | unaffected |

### 6.1 Bundle contract

Directory: `C:\jpfactor\out\bundle`, or env `EQUITYLAB_FACTOR_DIR`. Read by `factor.py` at start-up; a broken bundle is ignored with a message in the footer, it never stops the app.

Model form the files must satisfy, for every day *t* and stock *i*:  `r(i,t) = MKT(t) + Σ_k X(i,k,t)·f(k,t) + f(industry of i, t) + u(i,t)`, with exposures *X* already lagged (the value dated *t* uses information up to *t−1*).

| File | Layout | Notes |
|---|---|---|
| `meta.json` | keys `styles` (list of style names), `industries` (list of industry names), `n_days`, `factor_first`, `factor_last`, `built_at`; optional `labels` | `n_days` < 500 makes the screen show "Indicative" |
| `exposures_latest.csv` | one row per stock: `Code`, `IND`, one column per style | `Code` = 5 characters, code + `0` (`72030`); the 4-character code is also accepted. `IND` must be one of `meta.industries`. Style values are standardised exposures (cap-weighted mean 0, standard deviation 1) |
| `factor_cov_annual.csv` | square matrix; first column and header = factor names `MKT`, each style, each industry | annualised covariance of daily factor returns, in decimal return units (0.055 = 23.5% vol) |
| `factor_returns.csv` | first column `Date` (ISO), then one column per factor name as above | daily, decimal |
| `specific_risk.csv` | `Code`, `sigma_daily` | daily standard deviation of the specific return, decimal |
| `exposures_recent.parquet` | long: `Date`, `Code`, one column per style | daily exposures for the dates in `factor_returns.csv`; needs `pyarrow` |

Rules EquityLab applies: a style or industry whose variance in the covariance matrix is `NaN` or 0 is dropped (at home: `DY`, `LEV`, no data). Stocks outside the model's estimation universe get a substitute specific risk (their own 60-day variance minus factor variance, floored at the median) and the share of the basket affected is printed. Industry names are translated with the same TSE-33 table as sectors. English style names come from `factor.LABEL_EN`; an unknown style falls back to the bundle's own label.

Consistency that must hold between bundle and database: the dates of `factor_returns.csv` must be dates of the price calendar (attribution uses only the overlap), and the bundle should be no more than a few business days older than the latest price.

### 6.2 Building the bundle at the office

The code exists and already reads BloombergDB; it has only ever been run on the development machine.

1. Copy `C:\jpfactor` (code, `data\master_snapshot.csv`, `data\n225_current.csv`, `data\n225_membership_changes.csv`). Packages: `pandas`, `numpy`, `pyarrow`.
2. `python -m pytest -q tests` (convention tests, no database needed), then `python build.py` (about 30 s) → `out\bundle`. Styles whose inputs are missing are dropped automatically and the build does not stop; the log line "descriptor coverage on the latest date" shows which styles made it.
3. `python tools\check_contract.py` in EquityLab: check C15 reports the bundle's dates, styles and overlap. Restart EquityLab.
4. Re-run `python build.py` after each database update.

Things to know before relying on it:

- **jpfactor reads more of the database than EquityLab does**: `get_prices`, `get_facts(EQY_SH_OUT)`, `get_fundamentals`, `get_estimates(fperiod="1BF")`, `get_series(TPX Index, USDJPY Curncy, GTJPY10Y Govt)`. If the office database changed any of these, jpfactor needs the same kind of adaptation as EquityLab; its single access point is `jpfactor\data_bbg.py`.
- `data\master_snapshot.csv` (sectors, TOPIX size segment) is a **static snapshot** exported on the development machine. Listings after that date are missing from the model until it is refreshed.
- At home the model is estimated on 122 days because prices start in 2025-01. Risk decomposition needs a longer history to be trustworthy; DB_REQUIREMENTS.md stage 3 (backfilling prices) is what fixes that.
- Factor definitions, validation history and open items: `C:\jpfactor\docs\FACTOR_SPEC.md` and `BBG_FACTOR_BUILD.md` (both in Japanese; section 10 of the latter is the office procedure).

If the office decides not to run jpfactor, nothing needs to be done: leave the bundle directory absent.

## 7. When the office database differs

Run `python tools\check_contract.py` first; it tells you which of the calls in section 4 breaks. Then choose one route.

**Route A — adapter module (recommended; EquityLab code stays untouched).** Write a small module that exposes the nine names in section 3 with the contracts in section 4, translating from whatever the office database offers, and point EquityLab at it:

```python
# C:\EquityLab\office_db.py   (example skeleton — adjust the bodies)
import bloombergdb as _b            # or the office's own access layer

class config:                        # engine.data_root() calls <module>.config.data_root()
    @staticmethod
    def data_root():
        return _b.config.data_root()

def get_universe():
    u = _b.get_universe()            # rename / derive columns so that ticker, sec_code, name, segment exist
    return u.rename(columns={"security_name": "name", "market": "segment"})

def scan_panel(tickers, field="close", adjust=False, **kw):
    return _b.scan_panel(tickers, field, adjust=adjust, **kw)      # must return JPY, split-adjusted when adjust=True

def get_series(ids):         return _b.get_series(ids)             # columns series_id, obs_date, value
def get_point(tickers, f):   return _b.get_point(tickers, f)       # dict; CUR_MKT_CAP in yen, EQY_DVD_YLD_IND in percent
def fundamental_factors():   return _b.fundamental_factors()       # ticker, roe (percent), pbr, per
def get_index_members(i):    return _b.get_index_members(i)
def status():                return _b.status()                    # daily_latest, daily_rows, point_rows
```

```powershell
$env:EQUITYLAB_DB_MODULE = "office_db"      # module name importable from C:\EquityLab
python tools\check_contract.py
python -m equitylab.server
```

**Route B — edit `engine._build_raw()`.** It is about 60 lines and is the only function that reads the database (plus `status()` in `engine.load`). Its return value is a plain dict of arrays; keep the keys and shapes and EquityLab neither knows nor cares where the data came from. Bump `CACHE_VER` after changing it.

Environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `EQUITYLAB_DB_MODULE` | `bloombergdb` | data-access module (Route A) |
| `EQUITYLAB_DB_ROOT` | `<module>.config.data_root()` | root that contains `ref\`; sibling `baskets\` |
| `EQUITYLAB_DB_REF` | `<data root>\ref` | reference CSV directory only |
| `EQUITYLAB_FACTOR_DIR` | `C:\jpfactor\out\bundle` | factor bundle |
| `EQUITYLAB_BROWSER` | Edge, then Chrome | executable used to print the report to PDF |

## 8. Cache and refresh

- The panel is pickled to `data\cache\panel.pkl`. It is rebuilt when `status()` changes (`daily_latest`, `daily_rows`, `point_rows`), when a reference CSV is added or modified, or when `CACHE_VER` in `equitylab\basket\engine.py` changes. `python -m equitylab.server --reload` forces a rebuild.
- The running server does not notice a database update: restart it after the daily ingest.
- The factor bundle is read at every start (about 1 s) and is not cached.

## 9. Acceptance on the office machine

1. `python tools\check_contract.py` → `READY`. Attach `out\contract_check.md` to the hand-over.
2. `python tools\db_audit.py` → every P0 requirement passes (DB_REQUIREMENTS.md).
3. `python tests\basket_smoke.py` → `OK`. It asserts, among others: a TOPIX replica has beta 1, TE 0 and zero active exposures; a replica of each synthetic benchmark has zero excess return; a −10% TOPIX scenario moves the replica by about −10%.
4. Open the app, load a basket whose numbers you know from another system, and compare market cap, ADV and weights by eye. Units are the usual cause of a mismatch: yen vs millions, percent vs fraction.

## 10. Reference values on the development machine (2026-12-01)

For comparison when something looks off at the office. The home database stops at 2026-07-17.

| Item | Value |
|---|---|
| `get_universe()` | 3,698 rows; segments Prime 1,550 / Standard 1,549 / Growth 589 / null 10 |
| Close panel | 375 days × 3,694 tickers, 2025-01-06 to 2026-07-17; index of ISO date strings |
| Toyota (7203) | close 2,899.5; turnover ¥103bn on the last day; market cap ¥42.3tn; bid / ask 2,895.5 / 2,900.0; P/B 0.95; P/E 9.8; dividend yield 3.45; ROE 10.1 |
| `get_point` coverage | market cap and sector 3,694; bid / ask about 1,640; P/B 1,640; P/E 1,564; dividend yield 1,552 (TOPIX names only) |
| `fundamental_factors()` | 1,637 rows |
| `get_index_members("TPX Index")` | 1,637 |
| Index series | all six present to 2026-07-17 (history from 2015) |
| Driver series | USD/JPY 162.40; JGB 10y 2.732 (to 2026-07-10); S&P 500, Nasdaq 100 to 2026-07-17; WTI to 2026-07-10 |
| TOPIX weights | `topixweight_20260630.csv`, 1,638 rows, weights sum 0.991 before the residual is spread |
| `jpx_master` | absent |
| Factor bundle | built 2026-11-10; 19 styles in meta (17 usable), 33 industries; 122 days, 2026-01-20 to 2026-07-17 |
| Result | `check_contract.py`: READY, 1 optional warning (no `jpx_master`); `db_audit.py`: 8 of 26 pass |

## 11. Database functions EquityLab does not use

`get_facts`, `scan_panel(..., "close_volume")` and `get_universe(active=False)` are called only by `tools\db_audit.py` (coverage checks) and by jpfactor. Changing them at the office does not affect the EquityLab screen or report; it does affect the audit and the factor build. `get_prices`, `get_fundamentals`, `get_estimates` and `get_events` for dividends and buybacks feed the stock panel (section 4.7c) as well.
