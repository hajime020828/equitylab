# EquityLab

One app for Japanese equities on BloombergDB: the market, single stocks, a screener, factors, a chart wall, baskets, and a view of the database itself.
`python server.py` → http://127.0.0.1:8791/ (baskets: `/basket/`, notes in `docs\BASKETS.md`).


Single-stock analysis and a market screener for Japanese equities: price and technical indicators, valuation against
its own history and against peers, supply and demand (short positions, margin balances, JSF loan trading,
exchange lists) and financials and disclosures (earnings summaries, company forecasts, annual securities reports,
timely disclosures). Local only; standard-library server, plain JavaScript, no build step and no CDN.

```
python server.py             start the server and open http://127.0.0.1:8791/   (or a shortcut to server.py)
python server.py --no-open   same, without opening the browser
python collect.py daily      collect today's public files (run once a day, see below)
python collect.py status     what has been collected
python -m equitylab.screen           rebuild the screener table now (otherwise built when first needed)
python tests\smoke.py        checks (needs the archive; no network)
```

Needs Python 3.10+ with `duckdb`. Collection also needs `xlrd` (short positions) and `PyMuPDF` (margin balances).
At the office it runs on BloombergDB alone and needs nothing beyond what BloombergDB itself needs: see "Running on
BloombergDB alone" below.

## Source of prices and financials

BloombergDB is the base: when it can be opened it is used for prices, financials, the market page and the chart wall
(`EQUITYLAB_SOURCE=auto`, the default). The J-Quants archive is used only where there is no BloombergDB, or with
`EQUITYLAB_SOURCE=archive`. Reported short positions are no longer shown anywhere (they cannot be had in the office);
the collector and the store still hold them.

With BloombergDB the market page reads its series: TOPIX, Nikkei 225, MSCI Japan, TSE REIT, S&P 500, Nasdaq 100,
Euro Stoxx 50, Hang Seng, the 33 TOPIX sector indices (TPFISH … TPSERV, checked against the archive's sector indices),
currencies, yields, VIX, MOVE, crude and gold. A series that is not held is left out. Indices are held as a close
only, so their charts are lines. Investor-type flows, the short-sale ratio, forecast tracking and the moves after
earnings need the archive and are absent.

**Universe.** Gainers, losers, most traded and the lists of the chart wall rank within a universe chosen on the page:
TOPIX 100 (Core30 + Large70), TOPIX 500 (+ Mid400, the default), TOPIX, Prime, or all listings. The three broad ones
also require ¥300mn traded a day. The size groups come from the JPX weight file or the seed file in `ref\`.

## Screens

| Tab | Content |
|---|---|
| Start page (Market) | The market on the last day held: TOPIX and the market, size and style indices with a chart, the 33 sectors as a heat table (1D to 1Y, short-sale ratio), breadth (advancers and decliners, share above the 25- and 75-day average, new 52-week highs and lows, turnover), gainers, losers and most traded, weekly net buying by investor type, the short-sale ratio, margin balances, global figures, medians of valuation by market segment and size. Below it, the supply-and-demand lists (short positions, lending fees, regulations) and the last date of every dataset |
| Overview | The stock on one page. Snapshot of growth, profitability, balance sheet, cash flow and returns, valuation and momentum with the position in the sector, and plain statements of what the figures say; price against TOPIX; earnings by year and by quarter; guidance (progress against the usual, first forecast / last forecast / result by year, number of changes); price moves after earnings; ROE and its parts; margins; balance sheet; cash flow and shareholder returns; segments by year; short positions and margin balances; latest disclosures |
| Screener | Every listing with price and momentum, valuation, fundamental and supply-and-demand measures. Filter by market, sector, size and a minimum / maximum per measure; eight presets; sort by any column; CSV. A row opens the stock |
| Day | One market day as facts: the day in brief (sentences built from the figures), indices with the rank of the move among the last 250 sessions, the streak and the distance from the averages and the high, overseas closes before the session, rates and currencies, sectors best to worst, size and market segments, what moved TOPIX (approximate contributions by stock and sector), the largest rises and falls and the most traded within the chosen universe, unusual turnover, new highs and lows. Any of the last sixty-odd days. **Copy for AI** copies an instruction (Japanese or English) and the same facts as text, to paste into an AI that then writes the market wrap. Prices hold no reasons: the text says so and tells the AI not to invent them |
| Calendar | The dates a desk watches, a month at a time: central-bank decisions, economic releases, SQ and US option expiry, index changes (TOPIX, Nikkei 225, MSCI, FTSE) on the day index funds trade, the last day with rights, earnings announcements of the chosen universe, and closures in Tokyo and abroad. Times in Tokyo time, sessions to go, filters by kind, region and weight, the day's detail with its source, and the month as text to paste |
| Factors | What seven factors earned in the chosen universe over 1D / 1W / 1M / 3M (best fifth less worst fifth, and each fifth), the three-month path, two factors crossed in thirds with the mean return and count of each cell, a combined score from any of the factors with the return of its fifths, and the companies ranked by it with every factor score |
| Data | What the database holds: every dataset with rows, securities, first and last date, how full each column is, rows per date and the latest rows (of one code or series if typed); the series, reference fields, facts, estimates and events by kind; ingest runs; the factor definitions with the column each part comes from; EquityLab's own files |
| Charts | A wall of small price charts for a list: gainers, losers, most traded, near the 52-week high, a sector, a size group, a screener preset, the screener's current filter (its Charts button), codes typed in, the TSE indices and the 33 sector indices. Period 3M to 5Y, candles or line, 25- and 75-day averages, volume, three tile sizes. Twenty-four charts at a time, more as the page is scrolled. A chart opens the stock |
| Technical | Candles with 25 / 75 / 200-day averages and a Bollinger band, RSI, MACD, relative strength against TOPIX, drawdown, realized volatility, rolling beta, and returns ranked within the TSE-33 sector |
| Valuation | P/E on the forecast and on actual earnings, P/B and dividend yield through time with mean, ±1σ and percentile over the window shown; forecast and actual EPS against price; the 15 sector peers nearest in market cap |
| Supply & demand | Reported short positions in total and by holder, every report, margin balances (standardized / negotiable), JSF balances and lending fee, short-sale share of sell value, lists and regulations with history |
| Financials | Annual and single-quarter results, forecast revisions and progress, annual-report items (employees, salary, R&D, capex, shareholder composition, segments), the statements by year from the annual reports (income, balance sheet, cash flow, returns) and segments by year |
| Disclosures | The timely-disclosure list by type, with a title filter |

URL: `/?code=7203#sd` (tabs `ov`, `tech`, `val`, `sd`, `fin`, `disc`), `/?view=screen` for the screener and
`/?view=screen&preset=Value` to open it on a preset, `/?view=charts` for the chart wall
(`&list=sector&sec=Banks`, `&list=mine&codes=7203,6758`). Press `/` to search by code or name.

## Data

| Dataset | Source | Notes |
|---|---|---|
| Prices, TOPIX, earnings summaries, short-sale share | J-Quants archive (`C:\JQuantsAPI\data\jquants.duckdb`) | Frozen at 2026-11-24. Prices from 2008. |
| Prices after the archive | BloombergDB, when it holds later dates | Spliced on the last common date. |
| Short positions, margin balances, JSF balances and fee, lists | Archive for history, then `data\collected.db` from `collect.py` | See the gaps below. |
| Annual securities reports | EDINET database (`EDINET\edinet_full_data.db`) | |
| Timely disclosures | TDnet store (`C:\JQuantsAPI\TDnet\tdnet_store.db`) | List only. Not collected here: the TDnet site disallows crawling. |

Paths are in `equitylab\config.py`; each can be overridden with an environment variable `EQUITYLAB_*`.

### Collection

`python collect.py daily` fetches five public files, one request at a time with a two-second pause, and keeps the raw files
under `data\raw`. Run it once a day after 18:00 JST.

| Command | Source | Kept by the source |
|---|---|---|
| `jsf` | JSF loan-trading balances, lending fees, restrictions (CSV) | the latest day only |
| `margin` | TSE daily margin balances (PDF) | five business days |
| `short` | JPX short-position reports (XLS) | about thirteen months |
| `flags` | TSE daily-publication list and margin regulations (HTML) | the current list only |

A day that is not collected cannot be recovered for `jsf`, and after a week for `margin`.
The files are for personal use: JPX and JSF do not permit redistribution, so do not share `data\`.

### Known gaps

- Prices stop at 2026-11-24 until a price source is connected; market cap, valuation, returns, technical indicators
  and the screener are as of that date. The screener reads the archive only, not the BloombergDB extension.
- Margin balances: 2026-11-21 to 2026-11-26 are missing (after the archive, before the first collected file).
- JSF balances: 2026-10-09 to 2026-12-02 are missing; the archive covers 2026-08 to 2026-10 only, and for names also
  listed in Nagoya (Toyota, for one) it holds no Tokyo rows.
- Short-sale share of sell value has no public source after the archive.
- Timely disclosures stop at the last date of the TDnet store.
- Annual reports (EDINET database) end with fiscal years to 2025-03: the statements, ROIC, net cash, cash-flow items
  and segments are one year older than the latest earnings summary for most companies. Five reports are held, so
  six years at most.
- Statements under IFRS use company-specific element names. Debt is the sum of the loan and bond lines that match
  the patterns in `fundamentals.py`; a company with other names shows no debt figure (and no net cash or ROIC).
  Lease liabilities are not counted as debt. Sales by region are not tagged in the reports and are not shown.
- The market page shows the last day held, not today. The Nikkei 225 is not in the archive. Global figures (FRED)
  are frozen with the archive and carry their own dates. Margin balance values exist from 2026-09-25 only.

## Running on BloombergDB alone (the office)

When the J-Quants archive is not on the machine, EquityLab takes the universe, prices, TOPIX and financials from
BloombergDB instead. Nothing is installed and nothing is edited: copy the folder and start it.

| Setting (environment variable) | Default | Meaning |
|---|---|---|
| `EQUITYLAB_SOURCE` | `auto` | `auto` = the archive when its file exists, otherwise BloombergDB; `archive`; `bbg` |
| `EQUITYLAB_DB_MODULE` | `bloombergdb` | Module with the BloombergDB public functions, or an adapter  |
| `EQUITYLAB_DB_PATH` | | Directory to import that module from, when it is not installed (for example `C:\EquityLab`) |

Only public functions are called, and only ones listed in EquityLab's data contract
(`C:\EquityLab\docs\DATA_CONTRACT.md`, section 4), with the units stated there: `get_universe`, `get_prices`,
`scan_panel` (close, turnover), `get_series` (`TPX Index`), `get_point` (`CUR_MKT_CAP`, `EQY_DVD_YLD_IND`),
`get_fundamentals`, `get_estimates` (`1BF`), `get_events` (earnings, dividend), `status`, `config.data_root`.
A database that passes `python tools\check_contract.py` serves every page. Check with
`python tests\smoke.py` (the last two lines) or start the server: the first line it prints names the source.

What differs from the archive:

- **Forecast** is the analyst consensus for the current fiscal year (1BF), not the company forecast. P/E uses it,
  and falls back to trailing-12-month EPS.
- **Annual results** are the sum of four single quarters; the fiscal year end is read from the annual earnings
  events. Total assets, equity ratio and cash flow from operations are not available.
- **Dividend yield** today is Bloomberg's indicated yield; its history is the dividends of the previous 12 months.
- **Sector and size** come from the JPX weight file in `<data root>\ref` and, for names outside TOPIX, from
  `ref\sector33_seed_*.csv` (shipped; refresh it with `tools\make_sector_seed.py`).
- **Supply and demand** shows only what `collect.py` has collected on that machine (it needs internet access).
  With nothing collected, the start page is the screener.
- **History** is as long as the database's prices; per-share figures are taken to be on the current split basis.

## Definitions

- **Moving averages, Bollinger band.** Simple averages of 25, 75 and 200 closes; band = 20-day average ± 2
  population standard deviations. A day without a trade keeps the previous close.
- **RSI.** Wilder's, 14 days. **MACD.** 12- and 26-day exponential averages, 9-day signal.
- **Realized volatility.** Sample standard deviation of daily log returns over 20 / 60 / 250 days, × √252.
- **Beta.** Daily returns against TOPIX over 250 days (needs 200).
- **Valuation history.** A per-share figure takes effect on the day it was disclosed and holds until the next
  disclosure; with no successor for 550 days it is dropped. Forecast EPS is the company forecast for the year
  then running (the next year, from the full-year statement on); a statement without a forecast withdraws it.
  Actual EPS and book value are those of the last full-year statement. Mean, σ and percentile are over the
  window shown.
- **Screener.** Built from the last 320 trading days and the earnings summaries of the last three years, with the
  same functions as the stock page (`tests\smoke.py` compares the two). Returns are over 21 / 63 / 126 / 252
  trading days. Listings with no trade in the last ten days are left out. Kept in `data\cache\screen.pkl`
  and rebuilt when a last date changes (about ten seconds).

- **Statements** (`fundamentals.py`). From the annual securities reports, consolidated when the company
  consolidates. Cash = cash and deposits plus short-term securities. Debt = loans, bonds and commercial paper.
  Net cash = cash − debt. Free cash flow = operating cash flow − purchases of property, equipment and
  intangibles. Returned to shareholders = dividends paid + buybacks. ROIC = operating profit × (1 − tax rate)
  over the average of equity plus debt; the tax rate is the year's own, 30% when it cannot be measured.
  ROE = net income over average equity = net margin × asset turnover × leverage. Cash conversion cycle =
  receivable days + inventory days − payable days. Banks, insurers, securities and other financing companies
  get no debt, net cash, ROIC or free cash flow.
- **Guidance.** Per fiscal year, the first and the last company forecast made before the result, the result,
  and the number of times the forecast changed. Progress = cumulative figure over the latest full-year
  forecast; "usual" = the average share of the full-year result reached at the same quarter in the last five
  years.
- **After earnings.** Move from the last close before the announcement to the next close, and to the close four
  sessions later, each less the TOPIX move. An announcement at or after the close (15:00, 15:30 from
  2024-11-05) counts from that day's close.
- **Position in the sector.** Share of the TSE-33 sector peers the stock is better than on that measure
  (lower is better for P/E, P/B and reported shorts), from the screener table.
- **Market page.** Index returns over 1, 5, 21, 63 and 252 trading days and since the last close of the
  previous year. Breadth counts listed companies (ETFs, REITs and funds left out) from the screener's price
  panel; a new high is a close above every close of the previous 252 days. Short-sale ratio = short sales over
  all sell value. Net buying by investor type is weekly, TSE Prime, cash equities. With BloombergDB alone only
  TOPIX is available; sector returns are then the constituents weighted by capitalisation at the start of each
  period, and flows, short selling and global figures are absent.

- **Calendar.** `/api/calendar?uni=…` (`equitylab\events.py`). Each row says where its date comes from. *Rule*: computed
  (TSE holidays from the holiday law, SQ = second Friday or the session before, last day with rights = two sessions
  before the month's last session, TOPIX changes effective on the last business day and traded at the close before,
  Nikkei 225 effective the first business day of April and October, FTSE after the third Friday of the quarter month,
  US expiry on the third Friday or the session before when New York is shut). *Published*: dates from each
  institution's own page (the address is in the row), kept in the market-calendar repository (`C:\MarketCalendar`,
  `ref\calendar.en.csv`), whose weekly GitHub job re-reads those pages; the server pulls that repository when it
  starts. `ref\calendar.csv` is the copy used on a machine without it. The page warns when a series' dates run out. *Data*: earnings from BloombergDB (announced, then the date Bloomberg expects,
  otherwise "≈" last year's date moved to a weekday) and closures abroad from the holiday watch, or from
  `ref\holidays.csv` where there is none (`python tools\export_holidays.py` refreshes it). Your own dates go in
  `data\calendar.csv`, same columns. The calendar starts in 2022.
- **Factors.** `/api/factors?uni=…` ranks the universe (TOPIX 500 unless changed) on seven factors: value, growth,
  momentum, quality, revisions, low risk, small size. A score is the percentile rank of the mean rank of the factor's
  parts. Returns are those of equal-weighted fifths formed at the start of the period from the scores of that day
  (prices, volatility and consensus as of that day; reported figures are the latest, so over months this is an
  approximation). The page crosses two factors in thirds and combines any of them into one score, client-side, from
  the lagged scores the API returns.
- **Analysts and earnings (BloombergDB).** Weekly consensus EPS, target price and rating; revisions are symmetric
  changes over 4 and 13 weekly rows; the surprise is the EPS announced against the consensus before it. The database
  holds no future announcement dates: the next one is estimated as the same announcement a year earlier, moved to a
  weekday, and is marked "≈" wherever it shows.
- **Baskets and panels (Charts).** `equitylab\lines.py` reads the basket files EquityLab writes (`config.BASKETS`). "Basket
  holdings" charts every holding; "Baskets" draws each basket as one line against TOPIX; "My panels" draws any mix of
  listings, indices and baskets together, one panel a line of text (`Title: 7203, TOPIX, b:banks`). A basket's line
  starts at 100 on the first day shown and holds the positions from there, on split-adjusted closes.
- **Market segments.** No index of Prime, Standard or Growth is held, so the three lines are built from constituents:
  each day's return weighted by the capitalisation of the day before, chained from 100 (codes `MKT Prime`, `MKT Stand`,
  `MKT Growth`; in a panel: `Prime, Standard, Growth`). Standard and Growth are also universes for movers, charts and factors.
- **Factor scores by day.** Each build of the Factors page writes the day's scores to `data\factors.db`
  (asof, universe, code, one column a factor). Definitions are in `factors.FACTORS` and `factors.SOURCE` and shown on the
  Factors and Data pages.
- **Chart wall.** `/api/bars?codes=…&days=…` returns up to 60 listings on one calendar, split-adjusted as on the
  stock page. Past 520 days the bars are weekly (ISO weeks). The page also turns daily candles weekly when they
  would be thinner than 2.4 pixels; the averages are then 13 and 26 weeks. The change beside the price is over
  the period shown.

- **Split adjustment.** Prices and share counts are put on the basis of the last date held, from the archive's
  adjustment factors: `cf(date)` = product of the factors on later dates; price × cf, shares ÷ cf.
- **Reported shorts.** Sum of each holder's latest reported position of 0.5% or more of shares outstanding. A report
  below 0.5% closes the position. A position with no report for 365 days is treated as closed (holders that rename or
  merge never file the closing report).
- **Single quarter.** Cumulative figure minus the previous cumulative figure of the same fiscal year.
- **P/E, dividend yield.** On the company forecast for the current fiscal year; on the last fiscal year when there
  is none. The basis is shown under the figure.
- **Days of volume.** Margin long balance over the 20-day average volume.

## Files

```
server.py                start the app: python server.py, or a shortcut to it (works from any folder)
collect.py               collect the public files once a day: python collect.py daily
equitylab/               the Python package
  server.py              the one HTTP server: pages from web\, JSON under /api/ and /basket/api/
  config.py              every path and setting, and the environment variables that override them
  bbg.py, sources.py     read-only access to BloombergDB / to the archive, EDINET and TDnet
  market.py, day.py      the market page / one market day as facts and as text for an AI
  events.py              the market calendar: rules, published dates (C:\MarketCalendar), earnings dates, closures abroad
  stock.py               one stock; with tech.py (indicators), valuation.py (multiples), fundamentals.py (statements)
  screen.py              the screener table for every listing, and its cache
  factors.py             factor scores within a universe, what their fifths earned; keeps each day's scores
  charts.py, lines.py    bars of many listings for the chart wall / one line per stock, index or basket
  dbview.py              what the database holds (the Data page)
  collect.py, collected.py   public-file collection and its SQLite store
  basket/                engine.py (analysis), detail.py (description), extras.py (scenarios, trades, optimiser),
                         factor.py (risk model), ideas.py, store.py (the library), api.py (what /basket/api/ answers)
web/                     index.html; shared by every page: theme.css and shell.js (colours, header, menu), charts.js
  pages/                 the pages under /: app.js (routes, stock page, screener), home.js, day.js, cal.js, summary.js,
                         factors.js, grid.js (chart wall), db.js, style.css
  basket/                the page under /basket/, its three own chart kinds (heat map, stacked bars, radar), the PDF report
  icons/                 home-screen icons (manifest.json)
ref/                     TSE-33 sector seed, themes for basket ideas, calendar.csv and holidays.csv (copies of the market calendar's published dates and closures abroad, for a machine without them)
bloomberg/               fields and series wanted from Bloomberg, and the probes to run at the terminal
tools/                   database audit, contract check, backfill plan, report PDF, seed makers
tests/                   smoke.py, basket_smoke.py, basket_store_test.py, basket_ref_master.py, basket_bench.py, shots
docs/                    BASKETS.md, DATA_CONTRACT.md, DB_REQUIREMENTS.md, GLOSSARY_EN.md, MAINTENANCE.md
data/                    not in the repository: collected.db, baskets.db (the basket library), factors.db, cache\, raw\
```
