# BasketLab

Baskets are part of EquityLab: the code is `equitylab\basket\`, the pages `web\basket\`, the library `data\baskets.db`, and the address `http://127.0.0.1:8791/basket/`. Paths below are from the repository root.

A tool for **analysing and building** Japanese equity baskets (for professionals). Data comes from BloombergDB (`import bloombergdb`).

- **Fast**: at start-up the full panel of all names × all business days is loaded into memory, and the analysis is numpy vector arithmetic only
  (10 names ≈ 2ms / 500 names ≈ 15ms / all TOPIX names ≈ 40ms). Screening and name search are instant, inside the browser.
- **No dependencies**: the server is the Python standard library, and the front end is plain JS + Canvas with no build step.
  The only extras needed are the same `numpy / pandas / duckdb / pyarrow` that BloombergDB uses → **no pip needed, even on an offline office machine**.
  No CDN is used either (zero external traffic).

## Starting

```powershell
cd C:\BasketLab
python server.py            # → opens http://127.0.0.1:8791/basket/   (run.bat also works)
python server.py --reload   # right after updating BloombergDB: discard the cache and reload (normally detected automatically)
python server.py --host 0.0.0.0 --port 8791   # to view from another device, e.g. over Tailscale
```

Prerequisite: `python -m bloombergdb setup` has been run (`import bloombergdb` must work).
The first start takes 3–4 seconds for the DB scan; from the second start on it loads from `data\cache\panel.pkl` in under 1 second. If the last date or the row count of the DB changes, the cache is rebuilt automatically.
If the port is already taken (usually BasketLab is still running in another window), the server says so and stops instead of starting a second copy on the same port.

## Screen

| Where | What |
|---|---|
| Left: **Editor** | Code + quantity. The unit is Shares / Weight / Notional (¥mn). Negative = sell (long-short is supported). If the quantity is blank, the basket is equal-weighted. You can paste straight from Excel (`7203<TAB>1,000`, `7203 JT Equity`, and 5-digit codes also work). Search by company name or code to add a name |
| Left: **Builder** | Universe (TOPIX / Core30 / Large70 / Mid400 / TOPIX500 / Small / market segment / all names) × 33 sectors × conditions (market cap, ADV, PBR, PER, div yield, ROE, momentum, volatility, β) → sort and take the top N → weighting (equal weight / cap-weighted / TOPIX weight / inverse vol / ADV-proportional). Constraints on max weight and max %ADV, rounding to round lots of 100 |
| **Overview** | Performance, sector active weights, top names, liquidation curve, factors |
| **Holdings** | A list sortable on every column (weight / vs benchmark / %ADV / days to complete / cost / β / risk contribution / return / period contribution) |
| **Exposure** | Active weights vs TOPIX by 33 sectors, size segment and market segment; factor z-scores; valuation |
| **Liquidity & cost** | %ADV distribution, liquidation curve by participation, execution cost estimate, names with tight liquidity |
| **Risk** | Est. volatility / β / TE / VaR, risk contribution by name and by sector, correlation matrix |
| **Performance** | Cumulative, excess and drawdown; period returns; top / bottom contributors |
| **Ideas** | Candidate baskets by theme, factor, event and macro view, each with its reason and its record (see below) |

Header: **Save** (`data\baskets\<name>.csv`) / **Open** (saved baskets + `C:\BloombergDB\baskets\`) / **Export CSV** (code,side,shares… for order entry) / **Copy** (tab-separated).
A tab can be opened directly, e.g. `http://127.0.0.1:8791/basket/#risk` (ov / hold / exp / liq / risk / perf). The address follows the tab on screen, so the browser's Back / Forward step through the tabs, and each tab keeps its own scroll position. The `?open=…` part of a direct link is taken off the address once it has been applied: a reload then brings back the screen as it is, not the basket the link opened.
Long lists (Holdings, Editor) draw the first screenful and add rows as they are scrolled; "Show all" in Holdings draws every row at once (for Ctrl+F).

The saved CSV is `code,shares,weight,name`. Because it contains `code,weight,name`, it can be passed as-is to `python -m bloombergdb backtest`.

## Phone

Below 760px of width the same page switches to a phone layout: one pane at a time, picked from the bar at the bottom
(**Baskets** · **Analysis** · **Editor** · **Builder**). Tapping a basket opens its analysis; the tab row stays at the top while the
analysis scrolls; wide tables scroll sideways; the stock panel and the dialogs take the whole screen. On a chart, tap or drag
sideways to read values. Start the server with `--host 0.0.0.0` and open `http://<this PC's address>:8791/basket/` on the phone
(e.g. its Tailscale address). "Add to Home Screen" gives it an icon and, on iOS, a full-screen window (`manifest.json`, `icon-*.png`).
There is no login: only expose it on a network you trust.

## Basket list, description and single-stock panel

The left pane opens on **Baskets**: every stored basket (the library, then BloombergDB's read-only ones) with a one-line description, number of names, beta, one-month and one-year excess return and a one-year excess-return line. These list figures are always against TOPIX over one year at 10% participation, whatever the toolbar says, so rows can be compared; they are computed once per basket and cached until the basket or the data changes (`/api/baskets/summary`). Click a row, or walk the list with ↑ / ↓, to show that basket. Editing a basket and then picking another one sets the edits aside as a **draft** at the top of the list; nothing is lost and nothing is saved without pressing Save.

The line above the KPI strip says what kind of basket it is. It is generated by `detail.describe` from the analysis:

- **Size word**: Large-cap when Core30 + Large70 hold 60% or more of the weight, Small-cap when TOPIX Small holds 50% or more, Mid-cap when Mid400 does, otherwise Large/mid-cap, Mid/small-cap, Non-TOPIX or All-cap.
- **Adjective**: from the largest style tilt that has a word (active exposure of 0.3σ or more): value, momentum, contrarian, low-vol, high-vol, quality, growth. "contrarian" (low momentum) needs 0.75σ, because a small negative momentum tilt is usually a by-product of holding laggards, not a stance. "high-dividend" when the yield is 1pt or more above the benchmark.
- **Sector name** in front when one sector is 60% or more of the basket.
- **Tags**: the three largest style tilts, the two largest sector actives (3pt or more), beta (regression), tracking error, and days to trade 90%.
- Long/short baskets read "Long/short, dollar-neutral" (net within 5% of gross) or "net +x%", with net beta instead of beta.

Clicking a stock anywhere (Holdings, Top holdings, the constituent dialog, risk and contribution lists) opens the **stock panel** on the right (`/api/stock`, `detail.stock`); ‹ › or ← → step through the list it was opened from, and `/?open=<basket>&stock=7203` opens it directly. It shows:

- the position's slice of the basket (weight, active, %ADV, cost, risk and period contribution);
- price against the selected benchmark and the stock's own sector — the official TOPIX-33 sector index when the database has it, otherwise the sector built from its TOPIX constituents — with daily turnover. **Bars** switches the chart to daily open / high / low / close (split-adjusted) with volume underneath (`&pview=bar` in the URL). Under the chart: the window's high and low with their dates, the distance of the last close from each, where the close sits in that range, and the latest volume against the 20 sessions before it;
- returns against both;
- **Quarterly results**: the last eight quarters — sales, operating margin, net income, EPS, ROE — with the change on the same quarter a year earlier (the row whose period end is 12 months back, not simply four rows up; no growth rate is shown off a loss);
- **Consensus** (next fiscal year blend, 1BF): EPS, sales and target price now and their revision over 4 and 13 weeks, forward P/E, upside to the target, the rating and next year's EPS growth (2BF against 1BF), and a weekly chart of price, consensus EPS and target price rebased to 100 — whether the price led the estimates or followed them;
- **Dividends and buybacks**: dividends per share by ex-date (rows dated after the data date are declared or forecast payments, tagged "ahead"), the last 12 months' total and yield, the indicated yield, and the buyback amounts reported, with the last 12 months' total against market cap;
- **Earnings**: each announcement in the window is marked on the price chart (▼) and listed with the period, EPS against the estimate, and the return on the reaction day (the announcement day if it came out during the session, otherwise the next trading day) in absolute terms and against the benchmark;
- **Why it moved**: each day's return split into market + industry + Σ(style exposure × factor return) + stock-specific, summed over 1D / 1W / 1M / 3M and the window. It is a sum of daily returns (not compounded) and covers only days with factor returns;
- style exposures next to the sector's and the basket's, and the model's split of the stock's volatility;
- raw characteristics with the sector median and the stock's rank among sector peers (TOPIX names of the same sector when the stock is in TOPIX);
- the eight largest sector peers.

Names outside the factor model's universe get the price, returns and characteristics only. Bars, quarterly results, consensus and payouts are read from the database for one name when its panel is first opened (about 0.2 s, then kept until the data reloads); a section whose data the database does not have for that name is simply left out.

## Market tab: factor returns and how the baskets relate

The **Market** tab is not about the basket on screen (`market.py`, `/api/market`, cached until a basket or the data changes; `/#mkt`).

- **Style factor returns** and **Industry factor returns**: the factor model's daily factor returns summed over 1D / 1W / 1M / 3M and the whole estimation window, in %, with the factor's annualized volatility. A style's return is that of a portfolio with +1σ exposure to that style and none to the others; an industry's is net of the market and of styles. Click a period to sort; the chart draws the six largest style moves over that period. Only as long as the bundle's history (122 days on the development machine), so it shows what has been paying lately, not how today compares with past regimes.
- **Baskets: correlation of active returns**: every stored basket against every other over the last 250 days. Active return = the basket's return on gross minus its net exposure × TOPIX (a dollar-neutral long-short book: its own return). Current weights held fixed.
- **Most alike / Most opposite**: the pairs with the highest and lowest correlation, with the weight they hold in common (same side, % of gross). High correlation with little overlap means the same factors reached through different stocks.
- **Basket scoreboard**: active return over 1W / 1M / 3M (sum of daily), tracking error, and each basket's nearest and most opposite basket. Click a name to open it.

## Calculation definitions (important assumptions)

- **Prices**: BloombergDB split-adjusted closes (dividends not included = price return). Notionals are computed at the latest close.
- **ADV**: average traded value over the last 20 business days. **%ADV = notional / ADV**. Days to complete = %ADV / participation.
- **Execution cost (approximate)**: `spread/2 + 0.7 × daily σ × √(notional/ADV)` (temporary impact, square-root model).
  The spread is the PX_BID/PX_ASK snapshot in BloombergDB (names with no quote use the median within the basket).
  The coefficient 0.7 is a common rule of thumb and has **not been calibrated on our own execution data** (it can be changed via `impact_k` in `/api/analyze`).
- **Risk**: an ex-ante estimate that applies the current weights to the sample covariance of the last 250 business days (not a factor model).
  With TOPIX as the benchmark, β / TE are computed against "a synthetic series that applies the current TOPIX weights to the same period" → TE = 0 for a perfect replica.
- **TOPIX weights**: `C:\BloombergDB\data\ref\topixweight_*.csv` (published by JPX, rounded to 0.01%). For names shown as 0.00%, the residual is allocated in proportion to market cap,
  and the weights are drifted by price from the publication as-of date to the latest date. Check: buy-and-hold of these weights is
  +0.45pt against actual TOPIX over about 1.5 years, with a daily TE of 0.24%. In an environment without the CSV, cap-weighting of the TOPIX constituents is used instead (no free-float adjustment = rough).
  **Bloomberg free-float values are not used** (the `EQY_FLOAT` family is unreliable).
- **Sector**: TOPIX constituents use the TSE 33 sectors (from the CSV above). Non-TOPIX names fall back to Bloomberg's INDUSTRY_SECTOR (English).
- **Factors**: size / B/P / E/P / div yield / momentum (12-1) / volatility / β / turnover / ROE.
  Winsorised at 1–99% within the TOPIX constituents and standardised (clipped at ±3, missing = 0). The display is the basket weighted average − the benchmark weighted average.
- **Performance**: buy-and-hold "as if the current shares had been held from the start of the period" (no rebalancing, no costs).
  The window is a rolling Period, or **from** a date, and can stop at a **to** date (empty = the latest date). Only the performance
  figures follow the window (chart, excess, drawdown, contributions, attribution, the trailing-return table); holdings, exposures, risk
  and liquidity are always as of the latest date. The stock panel starts on the same day and always runs to the latest date.
- **Weights as of** (Editor, for weights and yen amounts): *Latest* reads the weights as today's — the shares they imply are held
  backwards, so the weights at the start of the window were different. *Period start* reads them as the weights on the first day of
  the window: the shares are fixed at that day's closes and held, as for a basket built on that date (e.g. a rebalance-prediction
  basket: from = the day it was built, to = the effective date). The Notional KPI and Holdings then show those shares at the latest
  prices. A share count needs no date, but prices are split-adjusted: enter shares on today's split basis.
  Direct link: `/?open=<basket>&start=2025-09-30&end=2025-10-31&at=start#perf`.
  *Date* gives the basket a weights date of its own — the day it was built. The shares are fixed at that day's closes (the last
  business day on or before the date) wherever the window starts, so one line shows both sides: before the date, a look-back with
  those shares (what the basket would have done); after it, what it did. The date is marked on the performance chart. Unlike the
  other two choices it is **part of the basket**: Save stores it (changing it adds a version), opening the basket brings it back,
  and the basket list shows it as `@yy-mm-dd`. Opening a basket without a date goes back to *Latest*. In the basket list, the
  Market tab and Compare, each basket is analysed on its own date. Not carried: CSV export (code and quantity only), and a saved
  basket used as a benchmark or as current holdings in Rebalance, which is read at the latest weights.
  Direct link: `/?open=<basket>&asof=2026-03-02#perf` (the date in the link wins over the saved one for that opening).
  For a name listed part-way through the period, the pre-listing dates are filled with its first price (contribution 0) — a note appears at the top of the screen.
  For a long-short basket it is P&L ÷ gross at the start of the period. To test a strategy (rebalancing, execution lag, costs), use `python -m bloombergdb backtest`.
- When Nikkei 225 is the benchmark, the "benchmark" column for sectors and factors remains TOPIX (Nikkei constituent weights are not held). Only β, TE and performance switch to Nikkei.

## Benchmarks and long-short

Choose with "Bench" on the toolbar. Open directly with `/?open=<basket name>&bench=<id>#perf`.

| Type | Contents | Constituent weights |
|---|---|---|
| Index | TOPIX / TOPIX Total Return (TPXDDVD) / Nikkei 225 / Nikkei 225 TR / MSCI Japan / TSE REIT Index (actual values from the BloombergDB series) | TOPIX family only |
| TOPIX size segments | TOPIX100 / TOPIX Core30 / Large70 / Mid400 / TOPIX500 / Small / TOPIX Equal Weight | Yes (TOPIX weights redistributed within the segment) |
| Market segments | TSE Prime / Standard / Growth (cap-weighted; no free-float adjustment) | Yes |
| Sectors | TSE 33 sectors (within TOPIX), e.g. Banks — id `sec:<English sector name>` such as `sec:Banks` | Yes |
| Saved baskets | `data\baskets\*.csv` and the BloombergDB baskets | Yes |

- A benchmark with constituent weights is the comparison basis for sector, size and factor active exposures, TE, risk decomposition and attribution. Its level is synthesised from prices on the assumption that "the current weights continued to be held" (it is not the official index value; only TOPIX uses the actual index values).
- For an index without constituent weights (Nikkei 225, MSCI Japan, TSE REIT Index), only β, TE and performance are against that index; the comparison basis for sectors, factors and risk decomposition is TOPIX (a note appears on screen). Attribution is not shown.
- The basket's performance does not include dividends, so the excess return against a total return index (TPXDDVD, NKYTR) is understated by the amount of the dividends.
- **Long-short bar**: a basket with both sides always shows a bar under the description, marked LONG / SHORT, with one line per leg
  (names, notional, beta, volatility, period return) and the net book. Its switch changes what the whole screen analyses:
  **Net** (the book), **Long leg** or **Short leg** (that side alone as a long-only basket vs the benchmark; the short leg is shown as if
  held long, so a rising line is a loss), and **Long vs short** (the long leg with the short leg as its benchmark: sector, size,
  characteristics and factor "active" figures are long − short). Legends and column heads say "Long leg" / "Short leg" instead of
  "Basket" in a leg view. On the performance chart the long leg is always green and solid and the short leg always orange and dashed. Direct link: `/?open=LS_sample&leg=lvs` (net / long / short / lvs). Opening another basket goes back to Net.
- When there are both longs and shorts, "Long − short spread" appears on the Performance tab. It is the difference (pt) between the two legs, each indexed to start = 100. Because it assumes the current shares continued to be held, the notionals of the two legs at the start are not necessarily equal.
- **Compare** (Performance tab): draw up to 8 other saved baskets on the cumulative performance chart. Pick them from the list above
  the chart; click a chip to remove one. Each is analysed over the same window and against the same benchmark as the basket on
  screen, at start = 100, with the Period and date settings applied to all; a basket saved with a weights date keeps its own, the others
  follow the "Weights as of" choice on screen. A long-short basket is drawn as its
  return on gross, like the net line of the basket on screen, so its level is not comparable with a long-only one in size, only in
  shape. In the net view the compared baskets take the place of the two leg lines. The table under the chart is the legend and
  gives names, return, excess, volatility, maximum drawdown, beta and TE (beta and TE over the last 250 days, as elsewhere).
  The choice is kept between sessions. Direct link: `/?open=bbg/core10&cmp=bbg/banks,bbg/semis,value_ls#perf`. API: `POST /api/compare`.

## Characteristics, constituents and per-stock factors

- **Characteristics** (Exposure tab, report page 2): raw weighted averages for the basket next to the benchmark — beta, B/P, P/B, E/P, P/E, dividend yield, ROE, momentum 12-1, 3-month return, 60-day volatility, turnover, market cap. Weighted by the absolute weight of each holding; a name without a value is left out of that item only (coverage is shown when below 90%). P/B and P/E are weighted harmonic means, B/P and E/P their inverse; names with non-positive book value or earnings are left out of those four. Momentum and 3-month return are clipped to the 1st–99th percentile of TOPIX names before averaging, and because they are weighted by today's weights they read higher than the index's own return over the period. Beta here is the average of single-stock betas, not the basket's regression beta.
- **Constituents** (Exposure tab): click a row in Sector, Size segment or Market segment to list its names — everything the basket holds there first, then every benchmark constituent it does not hold, by benchmark weight — with basket weight, benchmark weight, active weight and basic data. The footer gives the benchmark weight sitting in names not held. `Add` puts a name into the editor. Direct link: `/?group=sector:Banks#exp`.
- **Per-stock factors** (Holdings tab → Factors): one row per holding with raw values (beta, B/P, E/P, dividend yield, ROE, momentum, volatility, turnover, market cap) and, when the factor model is loaded, its exposure to every style (σ; blue positive, red negative). Three rows on top — Basket (weighted), benchmark, Active — tie the columns to the basket-level numbers. Every column sorts, so the names driving a tilt are one click away. Direct link: `/?hview=factor#hold`.

## Basket library (saved baskets)

Baskets are kept in a small SQLite database, `data\baskets.db` (env `EQUITYLAB_BASKET_STORE` overrides the path; standard library only). Code: `store.py`.

- **Save** (header) stores the basket in the editor under the name in the name box, exactly as typed: unit (shares / weight / ¥mn), quantities, and the notional for weight baskets. Saving under an existing name **adds a version** when the content changed; it never overwrites. An unchanged save does nothing.
- **Library** (header) opens the list: search by name or note, **Open**, **History** (every version with its date; open any of them, or "Make current" to bring one back as a new version), **Rename**, **Duplicate**, **CSV** (download), **Delete**, and a free-text **note** per basket (click the note cell).
- **Delete** moves a basket to the **Trash** tab, where it can be **restored** with all its versions, or deleted permanently (two clicks). A name freed by deleting can be reused; a restored basket whose name is taken comes back as `name (2)`.
- Saved baskets are also offered as **benchmarks** and as **current holdings** in the Rebalance view; renaming or deleting one updates those lists.
- The **BloombergDB** tab lists `<data root>\..\baskets\*.csv` read-only. To change one, open it and save it under a name of your own.
- CSV baskets saved by earlier versions in `baskets\` are imported once at the first start (the files are left in place and no longer read).
- Backup: copy `data\baskets.db`, or `python -m equitylab.basket.store export DIR` (one CSV per basket plus `baskets.json` with every version; `python -m equitylab.basket.store restore-json` reads it back). `python -m equitylab.basket.store list` prints the library; `python -m equitylab.basket.store import FILE.csv` adds a CSV. The database is not under git (`data/` is ignored).
- Keep the database on a local disk: SQLite on a network share is unreliable with several writers.
- Checks: `python tests\basket_store_test.py` (throw-away database).

## Scenarios, hedge, rebalance and optimizer

All four work on the current holdings held at fixed current weights over the last 250 business days. None of them models rebalancing rules or dividends.

- **Scenarios** (Risk tab): for each driver, impact = historical beta × a standard shock — TOPIX −10%, USD/JPY −5%, JGB 10y +25bp, S&P 500 −5%, Nasdaq 100 −5%, WTI +10%. Beta is the OLS slope of the basket's daily return on the driver's daily change (yield change in bp; US drivers use the previous US session). Columns: basket %, P&L in yen, active pt (same regression on the return vs the benchmark), ex-market % (slope when TOPIX is included as a second regressor) and the t-statistic. It is a sensitivity read-out, not a forecast, and unreliable when |t| < 2.
- **Tail risk** (Risk tab): historical VaR and expected shortfall at 95% from the same 250 daily returns, the worst 1 / 5 / 20-day runs, and what the basket did on the benchmark's five worst days.
- **Hedge** (Risk tab): minimum-variance hedge ratio cov(basket, index) / var(index) against TOPIX and Nikkei 225, the futures notional for the current gross, and the residual volatility. Index returns stand in for futures (no basis, roll or margin). For long-short baskets: beta and volatility of each leg, the correlation between legs, net beta, and the short notional that would make the book beta-neutral.
- **Rebalance** (header button, next to Copy; it is an action on the basket rather than a view of it, so it is not in the tab row. Click it again, ✕, or any tab to go back): pick a saved basket as the current holdings; the basket in the editor is the target. Output: trade list (shares, notional, %ADV, days, cost with the same cost model as the Liquidity tab), trade summary (buys / sells / net, one-way turnover as % of target gross, cost), a before / after comparison of the main metrics and the largest changes in sector and style active exposure. "Round lots of 100" rounds both sides before differencing. `Export trades CSV` writes all trades. A weight-based "current" basket is scaled to the target's gross notional. Direct link: `/?open=<target>&from=<current>#reb`.
- **Optimize** (Editor): re-weights the names already in the basket. Works for long-only and long-short baskets.
  - Constraints: **no side crossover** (a long stays long, a short stays short; a name can go to zero), each leg keeps its current size (so gross and net notional do not change), optional **max weight** per name (% of gross) and optional **max %ADV** per name (position ÷ 20-day ADV at the current gross notional). If the caps cannot hold a leg's size, it stops with a message saying how much the caps allow — it never relaxes a cap silently.
  - `Min vol` minimises the variance of the book (long-short: of the net return), with the covariance shrunk 20% toward its diagonal. `Min TE` minimises the variance of (book − net × benchmark) against the selected benchmark's fixed current weights (needs a benchmark with constituent weights; for a dollar-neutral book it is the same as `Min vol`).
  - Optional **Beta-neutral**: net beta 0 for a long-short book, beta 1 for a long-only basket (each stock's 120-day beta vs TOPIX).
  - Optional **Sector-neutral**: for every sector held, net sector weight = net exposure × benchmark sector weight. For a dollar-neutral long-short book that means longs and shorts cancel inside each sector; for a long-only basket it means benchmark sector weights, rescaled to the sectors the basket holds.
  - Optional **Style-neutral** (needs the factor model): pushes the active tilt on every style to zero (long-short: net exposure 0; long-only: the benchmark's exposure). Click a style under **Keep** to leave its tilt alone, so the intended bet stays and the side bets go. Removing some 15 tilts at once is rarely exactly possible with a few dozen names and fixed sides, so this is a heavy penalty on the squared tilts, not an equality: the result is the closest the names allow, the largest tilt left is reported, and the result box shows every tilt before and after. Tilts that are tied to the kept one cannot be removed (cheap stocks have low ROE: a value book is not ROE-neutral unless ROE is kept too). Takes a few seconds. `/?open=<basket>&pane=edit&opt=min_vol&optmax=4&optsty=BP,EY,ROE` runs it directly.
  - Beta-neutral and Sector-neutral are exact equalities (augmented Lagrangian). They can force large changes: a sector held on one side only must go to zero, so without a max weight the optimizer may concentrate the book in the few sectors held on both sides and drop the rest. With a cap that makes this impossible, it returns the closest compromise and reports the remaining gap ("sector gap +10.0pt in Banks") — it does not claim neutrality it did not reach.
  - Optional **Max turnover** (one-way, % of gross, measured from the weights currently in the editor): if the optimum would trade more than that, the result stops part of the way along the straight line from the current weights to the optimum. Sides and leg sizes still hold on that line; caps and neutrality are then only partly reached, and the result says how far it got. Every run reports the turnover and its estimated cost (same cost model as the Liquidity tab). The result summary stays under the panel until the next run.
  - Fitted and measured on the same 250 days, so the reported volatility / TE are in-sample and optimistic, especially with many names. Solver: projected gradient (FISTA) in numpy, each leg projected separately; no external library.
- Code: `extras.py`. Checks in `tests\basket_smoke.py` (TOPIX replica → −10% for a −10% TOPIX shock and zero active impact; trade counts; optimizer constraints; min TE vs Core30 with all Core30 names recovers the benchmark).

## Ideas tab: candidate baskets with their reason and their record

The **Ideas** tab is not about the basket on screen (`ideas.py`, `/api/ideas?uni=t500|topix&n=20|30|50`, cached until the data changes; `/#idea`).
It lists candidate baskets in four families, each as a card with the case in one sentence, the numbers behind it and what its record says.

| Family | How the names are picked |
|---|---|
| **Theme** | A fixed list per theme from `ref\themes.csv` (columns `theme, code, note`; a copy in the database's `ref\` folder wins). Edit the file to add your own. Names trading under ¥100mn a day are left out. The lists shipped with BasketLab are a starting point written from general knowledge: review them before showing them to a client |
| **Factor** | The top N of the universe on a style or a blend: low P/B, low P/E, dividend yield, 12-1 month momentum, low volatility, ROE, ROE + earnings yield, P/B + momentum, yield + low volatility, one-month laggards |
| **Event** | Earnings winners (beat TOPIX by 3pt or more on the day the market reacted, last 30 business days), estimate upgrades (consensus EPS over 13 weeks), active repurchasers (open-market buybacks over 12 months / market cap), new 52-week highs |
| **Macro** | Names whose 5-day return moved with or against USD/JPY, the JGB 10-year yield, Nasdaq 100 or WTI over 250 days, after taking out what TOPIX explains (ranked by t-statistic) |

- Universe: today's TOPIX500 (or TOPIX) members trading ¥300mn a day or more. Baskets are equal-weighted; rule-based ones take at most a quarter of their names from one sector.
- **Record** — the evidence. A basket picked on today's data and held backwards always looks good, so that line is never offered as proof. Instead the rule is run on each past
  formation date (every 21 business days) with what was known that day — past prices, results already announced (`fundamental_factors(asof=)`), the estimates and buybacks on
  file — and the next 21 days are measured against TOPIX: average, share of dates ahead, t-statistic. Earnings winners are measured as an event study (every past reaction of 3pt
  or more, the following 21 days). Macro baskets get a split-sample check: picked on the older half of the 250 days, sensitivity measured on the newer half.
  Themes are lists, not rules, and dividend yield has no history on file: those cards say "No record".
- The tag on each card: **Record supports it** (t ≥ 2; for macro, the sensitivity carried over), **Record inconclusive**, **Record does not support it** (t ≤ −2, or the
  sensitivity did not carry over). With about 1.5 years of prices most rule records are inconclusive; a longer database sharpens them without any change here.
- **Looking back** (the small line and the 1M / 3M figures) is what today's names did. It describes the basket and proves nothing.
- Limits that stay: the universe is today's members with today's liquidity, and the database holds no delisted names, which flatters the record a little. No costs.
- Macro sensitivities use 5-day returns because the yen, US markets and oil move after the Tokyo close; on same-day returns the sensitivities did not survive the split-sample check.
- **Open** loads the names into the editor (weights, with the data date as the basket's weights date, so later data shows what it did after it was built). **Pitch report** opens
  the report with a page in front — the case, how the names are picked, what the record says, the names, and what the page does not show. A basket opened from Ideas keeps that
  page for the header's Report button until its names or weights are edited.
- A family or card that cannot be built says why under "How to read this page" (for example, too few earnings reactions outside the results season).
- Check: `python tests\basket_smoke.py` (weights sum to 100, no missing numbers, and no signal changes when the prices after the formation date are blanked out).

## Report (A4 portrait, PDF)

- "Report" on the screen opens the report in a separate tab for the basket, benchmark, period and participation currently in view. Output with "Save PDF" or "Print".
- Command: `python tools\make_report.py <basket name> [--bench ID] [--period N] [--out FILE]` (run while the server is up; the default output is `out\<name>_report.pdf`).
- URL: `report.html?open=<basket name>&bench=<ID>&period=<business days>`.
- 5 pages: Overview (the one-line description and its tags — the same text as on the screen, from `detail.describe` — key points, KPIs, performance, excess or L/S spread, the factor-profile radar of the basket against the benchmark, period returns) / Holdings and exposure / Risk and attribution / Scenarios and hedge (scenario table, tail risk, worst benchmark days, futures hedge, long-short legs) / Liquidity & cost, holdings, and assumptions.
- Baskets with more than 20 names get an appendix listing every holding (45 rows a page, up to 12 pages = 540 names; beyond that use Export CSV).
- The "key points" sentences are assembled mechanically from the numbers (they contain no interpretation or recommendation).
- The holdings table is limited to the number of rows that fits on one page (20–30 rows). The rest are aggregated into "+ n more names". For all names, use Export CSV on the screen.
- PDF conversion is done by the server launching headless Edge (Chrome if Edge is absent). If the browser is in an unusual location, set the env `EQUITYLAB_BROWSER` to the executable. On a machine with neither, use "Print" → save as PDF.
- The colour scheme is warm black + a single red (`web\basket\report.css`). Negative values are not shown in red. No logo or company name is included.

## Factor model (jpfactor bundle)

If `C:\jpfactor\out\bundle` exists (replaceable via the env `EQUITYLAB_FACTOR_DIR`), it is read at start-up and the following 3 outputs are shown. Without it, the tool reverts to the 9 simple z-scores. The loader is `factor.py`.

- **Exposure** (Exposure tab): every style in the bundle. The values are the bundle's (cap-weighted mean 0, standard deviation 1). Active = basket − TOPIX × net ratio.
- **Risk decomposition** (Risk tab): TE² = x'Fx + Σa²σ². x is the active exposure, F the factor covariance (annualised), a the active weight, σ the stock-specific risk. The contribution by factor is x_k·(Fx)_k (including covariances; can be negative). The comparison basis is always TOPIX.
- **Attribution** (Performance tab, TOPIX benchmark only): each day, (exposure of the previous day's holding weights − benchmark) × factor return is accumulated, and the remainder is "Specific & other". The 4 groups sum to the excess return. It is shown only for the period for which factor returns exist.

Assumptions and limitations:

- While the number of estimation days (`n_days` in `meta.json`) is below 500, the screen shows "Indicative", because the covariance is unstable.
- Styles whose covariance is NaN (those missing in the data source; DY and LEV as of 2026-11) are dropped automatically.
- For names outside the model's estimation universe (TOPIX), many style values are missing (= 0), and the specific risk is proxied by "60-day total variance − factor variance (floored at the median)". The share of notional affected is shown on screen.
- The benchmark's past weights are the current weights rolled back by price (the membership is treated as fixed).
- Check: `python tests\basket_smoke.py` (active 0 for a TOPIX replica; model TE and sample TE of the same order of magnitude for Core30 equal weight; sum of the attribution groups = excess return).

## Database requirements

What BasketLab and the factor model require from BloombergDB is in `docs\DB_REQUIREMENTS.md` (with requirement IDs).
`python tools\db_audit.py` judges each requirement as PASS / FAIL and writes `out\db_audit.md` (no Bloomberg terminal needed).

The interface BasketLab is built on — which database functions it calls, the columns, key formats and units it expects, the reference files, the factor bundle layout, and how to adapt when a machine's database differs — is in `docs\DATA_CONTRACT.md`.
`python tools\check_contract.py` checks that interface on the current machine and writes `out\contract_check.md`. Run it first on a new machine. To read a modified database without editing BasketLab, write an adapter module and set env `EQUITYLAB_DB_MODULE` (section 7 of that document).
Hand these two to the in-house AI to fill the gaps. Sector, Japanese name and index shares for all listed names can be supplied via `data\ref\jpx_master_YYYYMMDD.csv`
(if it exists, the TOPIX weights are computed every day as "index shares × latest close").

## Files

```
server.py      HTTP server (standard library) + saving/loading basket CSVs
engine.py      data loading (BloombergDB → memory) and analyze()
factor.py      jpfactor bundle loader (exposure / risk decomposition / attribution)
static/        index.html / style.css / app.js (screen) / charts.js (Canvas charts)
tests/smoke.py engine checks (e.g. β=1, TE=0 and active 0 for a TOPIX replica)
tests/store_test.py      basket library checks (throw-away database)
store.py                 basket library (SQLite): versions, trash, CSV import / export
tests/bench.py analysis time by basket size
tests/ref_master.py check of the jpx_master CSV reader
tools/db_audit.py   BloombergDB requirements check (one-to-one with docs/DB_REQUIREMENTS.md)
tools/office_backfill.py   procedure for filling the gaps at the office (shows / runs the existing bloombergdb commands stage by stage)
tools/export_jpx_master.py topix_index.db → data\ref\jpx_master_*.csv (with reconciliation against the published weights)
tools/probe_bbg_fields.py  checks unverified fields against real Bloomberg responses (office, terminal ON)
tools/make_report.py       creates the report PDF from the command line (server must be running)
docs/DB_REQUIREMENTS.md  database requirements
docs/GLOSSARY_EN.md      English terminology and units
docs/MAINTENANCE.md      what goes stale and how to refresh it; the definition of sector and where it comes from
tools/make_sector_seed.py  refresh ref/sector33_seed_*.csv (TSE-33 sector for every listed name)
ref/                     sector seed shipped with BasketLab
docs/DATA_CONTRACT.md    data contract: what BasketLab reads from the database and the factor bundle, and how to adapt
tools/check_contract.py  checks that contract on this machine
extras.py                scenarios, tail risk, hedge, rebalance trade list, optimizer
detail.py                basket description, list summaries, single-stock detail
market.py                factor returns, basket correlation and overlap (Market tab)
ideas.py                 candidate baskets and their record (Ideas tab); static/ideas.js draws it; ref/themes.csv holds the theme lists
tests/shots.ps1 captures every tab with headless Edge (layout check)
```
