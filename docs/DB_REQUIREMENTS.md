# EquityLab database requirements (for building out BloombergDB at the office)

Written 2026-11-30. This single file plus `out\db_audit.md` (the audit result) is written so that, handed to the in-house AI, it is clear what to add, how far, and in what order.

- Target DB: `C:\BloombergDB` (Parquet + meta.sqlite). EquityLab reads only the public functions of `import bloombergdb` and `data\ref\*.csv`.
- The requirements **can be machine-checked by ID (R01…)**. `python tools\db_audit.py` returns PASS / FAIL for each ID (no Bloomberg terminal needed).
  When a requirement changes, update both §3 of this document and `tools\db_audit.py`.
- The factor definitions themselves are in `C:\jpfactor\docs\BBG_FACTOR_BUILD.md` (22 styles, regression, validation criteria). This document does not duplicate them; it covers only **what the DB needs in order to run them**.
- The confidence in each Bloomberg field name is given under "Status". **"Unverified" means a candidate: its values and units have not been checked** (use it only after it has passed §6).

| Status | Meaning |
|---|---|
| Proven | Already fetched in BloombergDB and the values have been checked |
| Extend coverage | The field is proven. Only the names / period fetched need to be widened |
| Unverified | A candidate field name. Check values and units on the terminal before use |
| In-house data | Built not from Bloomberg but from the in-house TSE data feed / public files |

## 1. How to use (how to run it at the office)

```powershell
cd C:\EquityLab
python tools\db_audit.py              # judge the current state → out\db_audit.md
python tools\office_backfill.py       # show the gap-filling commands stage by stage (does not run them)
python tools\office_backfill.py --run 1     # run the given stage (Bloomberg terminal ON; if it stops at LIMIT, re-run the same command)
python tools\db_audit.py --fail-only  # confirm it is fixed. Exit code 0 if every P0 is PASS
python -m equitylab.server --reload             # reflect in EquityLab
```

Whatever can be filled with existing bloombergdb commands (extending coverage, backfilling) is called directly by `office_backfill.py`.
Only what needs new code (unverified fields, fetching delisted names, constituent history) is taken forward by pasting this document + `out\db_audit.md` into the in-house AI.

| Tool | What it does | Bloomberg | Checked at home |
|---|---|---|---|
| `tools\db_audit.py` | Judges requirements R01–R42 | Not needed | Run |
| `tools\export_jpx_master.py` | `topix_index.db` → `jpx_master_*.csv`. Reconciles with the published weights and, if they do not match, does not export `index_shares` | Not needed | Run (the home DB fails the reconciliation) |
| `bloomberg\probe_bbg_fields.py` | Fetches the 6 unverified items for 6 names and cross-checks units and definitions within Bloomberg → `out\probe_fields.md` | **Needed** | **Not verified** (only the message on a connection failure) |
| `tools\office_backfill.py` | Shows / runs the commands of stages 1–7 | Needed for stages 2–5 | Display only verified. **The stages that call Bloomberg have not been run** |

## 2. Diagnosis of the current state (home DB, as of 2026-11-30. The numbers will differ on the office DB, so always re-run the audit)

**PASS 8 / 26.** The home DB stopped updating at 2026-07-17, so the freshness items (R02, R08, R30) are expected to pass at the office. The other gaps are structural and should be the same at the office.

The answer to "is factor calculation difficult with the current BloombergDB": **the calculation can already be done (`C:\jpfactor` builds the bundle in about 30 seconds). What is lacking is not calculation but the depth and breadth of the data**, in the following 4 respects.

| Gap | Measured | What it breaks |
|---|---|---|
| Price history is shallow | From 2025-01-06 (375 business days) | Factor returns can be estimated for only 122 days. Covariance and specific risk are unstable, and the accuracy is not good enough for predicted risk or attribution. 2,000+ days are wanted to decide which definitions to adopt |
| Thin outside TOPIX | Shares, market cap history, fundamentals and quotes for 1,637–1,641 / 3,698 (44%) | For the roughly 2,000 names outside TOPIX, size, value and quality are missing (treated as 0). Factors and costs are unreliable for baskets that include TSE Standard and Growth names |
| Missing fundamentals / estimate items | No total assets, operating CF, operating income, equity (total amount), estimated DPS or estimated operating profit | Of the 22 styles, DY, LEV and QUALITY cannot be built, and G_OP is proxied by EPS |
| No point-in-time information | 0 delisted names, 0 records of TOPIX constituent history, no sector history | Backward-looking validation suffers survivorship bias and look-ahead |

The 10 styles built from prices (SIZE, NLSIZE, BETA, RESVOL, LOWVOL, MOM, STREV, TURN, YEN, RATE) already match the J-Quants version with a correlation of 0.96 or higher (`BBG_FACTOR_BUILD.md` §10-3). In other words, **the quality of the data is fine, and it can be used as-is once the quantity is added**.

The current weaknesses of EquityLab on its own (without the factor model) are the 5 unmet P0 items: quotes for TOPIX only (R06), TSE 33 sectors for TOPIX only (R07), TOPIX weights from a monthly CSV rounded to 0.01% (R08), no Japanese names (R10, possibly at home only), and freshness (R02, at home only).

## 3. Requirements list

Priority: **P0** = mandatory for EquityLab to work correctly / **P1** = needed by the factor model (jpfactor) / **P2** = enrichment.
"Current" is the measurement on the same home DB as in §2.

### P0 — mandatory for EquityLab

| ID | Data | Source (field) | Status | Pass criterion | Current |
|---|---|---|---|---|---|
| R01 | Daily prices (adjusted close), all listed names | `PX_LAST` → `prices_daily.close` | Proven | Latest-date close for at least 98% of active | PASS 99.4% |
| R02 | Same — freshness | Daily `update daily` | Proven | Latest date within 2 business days | FAIL (home stopped at 07-17) |
| R03 | Same — minimum history | — | Proven | At least 252 business days | PASS 375 days |
| R04 | Traded value | `TURNOVER` → `prices_daily.turnover` | Proven | 20-day average > 0 for at least 98% of active | PASS 99.9% |
| R05 | Market cap (latest) | `CUR_MKT_CAP` → `ref_facts` | Proven | At least 98% of active | PASS 99.9% |
| R06 | Quotes (latest) | `PX_BID` `PX_ASK` → `ref_facts` | Extend coverage | At least 95% of active | **FAIL 44.3%** (TOPIX only) |
| R07 | TSE 33 sector, size segment, Japanese name (all listed) | `ref\jpx_master_YYYYMMDD.csv` (§4-1) | In-house data | The file exists and covers at least 98% of active | **FAIL** (no file) |
| R08 | TOPIX constituent weights | `ref\topixweight_YYYYMMDD.csv` (published by JPX, monthly). Not needed once R07 contains `index_shares` | In-house data | As-of date within 45 days | FAIL (only 1 file, 153 days old) |
| R09 | Benchmark series | `TPX Index` `NKY Index` `TPXDDVD Index` → `series_daily` | Proven | Up to the latest price date | PASS |
| R10 | Company name (Japanese) | `NAME_KANJI` → `securities.name_jp` (`scripts\fix_names_en.py`) | Proven | At least 95% of active | FAIL 0% (not run at home) |
| R11 | Split-adjustment sanity | `corporate_actions` | Proven | At most 5 cases of \|daily return\| ≥ 60% among TOPIX constituents in the last 250 days | PASS 1 case |

### P1 — factor model

| ID | Data | Source (field) | Status | Pass criterion | Current |
|---|---|---|---|---|---|
| R20 | Long history of prices and traded value | Same as R01, R04. `build --from-prices 2014-01-01` | Extend coverage | From on or before 2015-01-31 | **FAIL** from 2025-01-06 |
| R21 | Delisted names | Identified from past constituents (§4-3). `securities.active=0` + prices | Unverified | active=0 rows exist and their prices are stored | **FAIL** 0 names |
| R22 | Shares outstanding history (monthly, all names) | `EQY_SH_OUT` → `facts_long` | Extend coverage | At least 95% of active · from on or before 2015-01 up to within 45 days | **FAIL** 44.3% · from 2021-01 |
| R23 | Market cap history (monthly, all names) | `CUR_MKT_CAP` → `facts_long` | Extend coverage | Same as above | **FAIL** 44.3% · from 2021-01 |
| R24 | Quarterly fundamentals (with announcement date, all names) | `SALES_REV_TURN` `IS_EPS` `TRAIL_12M_EPS` `NET_INCOME` `EBITDA` `RETURN_COM_EQY` `OPER_MARGIN` `BOOK_VAL_PER_SH` `CF_FREE_CASH_FLOW` + `ANNOUNCEMENT_DT` → `fundamentals` | Extend coverage | At least 90% of active · from on or before 2015-01 · announcement date missing in under 5% | **FAIL** 44.3% · from 2021-01 (announcement date missing: 0%) |
| R25 | 4 additional fundamentals items | `BS_TOT_ASSET`→`tot_assets`, `CF_CASH_FROM_OPER`→`cfo`, `IS_OPER_INC`→`oper_inc`, `TOT_COMMON_EQY`→`tot_equity` | **Unverified** | 4 columns in `fundamentals` | **FAIL** no columns |
| R26 | Analyst estimates 1BF | `BEST_EPS` `BEST_SALES` and others → `estimates` | Extend coverage | At least 65% of TOPIX · within 10 days · at least 2 years of history | FAIL (coverage of 72.5% passes; history is from 2025-01, i.e. 1.5 years) |
| R27 | 2 additional estimate items | `BEST_DPS`→`best_dps`, `BEST_OPP`→`best_opp` | **Unverified** | 2 columns in `estimates` | **FAIL** no columns |
| R28 | Macro series | `USDJPY Curncy` `GTJPY10Y Govt` → `series_daily`. `ingest --series --from 2014-01-01` | Extend coverage | From on or before 2015-01 up to within 5 business days of the latest price date | FAIL from 2021-01 (GTJPY10Y stopped at 07-10) |
| R29 | TOPIX constituent history (PIT) | Intervals in `index_membership`. For the past, see §4-3 | Unverified | The membership of 1 year ago can be reconstructed and differs from the current one | **FAIL** 0 records for the past |
| R30 | Nikkei 225 constituents and weights | `python -m bloombergdb nikkei --refresh` (Nikkei Indexes profile site; internet required) | Proven | `nikkei_weight` within 100 days | FAIL (153 days old) |
| R31 | Dividend history | `DVD_HIST` → `events(dividend)` | Proven | At least 80% of TOPIX | PASS 98.8% |

### P2 — enrichment

| ID | Data | Source | Status | Pass criterion | Current |
|---|---|---|---|---|---|
| R40 | Opening and closing auction volume | `prices_daily.open_volume / close_volume` | Proven | Last 60 days · at least 90% of active | PASS 99.8% |
| R41 | Margin balances, foreign ownership ratio | JPX "Outstanding margin trading by issue, week-end balance" (銘柄別信用取引週末残高); EDINET annual securities report (yuho) "Shareholding by type of holder" (所有者別状況) → `ref\margin_YYYYMMDD.csv` `ref\foreign_own_YYYY.csv` (§4-2) | In-house data | Both exist | FAIL |
| R42 | Factor bundle | `python build.py` in `C:\jpfactor` → `out\bundle` | Proven | Last date within 5 business days of the latest price date · at least 500 estimation days | FAIL (122 days. Resolved once R20 passes) |

**Not to be put in the DB**: `EQY_FLOAT` `EQY_FREE_FLOAT_PCT` (for Japanese equities values are returned but are unreliable). Free float is held as `index_shares` in R07 (the TSE number of shares for index calculation).
Stock-level short-selling ratios have no source (they existed only in J-Quants), so they are not made a requirement.

## 4. Specification of the new files

All of them go in `C:\BloombergDB\data\ref\`. UTF-8 (BOM allowed), with a header row, column names fixed to the lower-case English names in the tables below. The date goes in the file name as `YYYYMMDD`.
**Do not delete old files; keep them as history** (they are used for the sector and membership on past dates). EquityLab reads the single most recent file.

### 4-1. `jpx_master_YYYYMMDD.csv` — attributes of all listed names (R07, R08)

| Column | Required | Contents | Example |
|---|---|---|---|
| `code` | Required | 4-character security code (codes containing letters are allowed) | `7203` `285A` |
| `name_jp` | Recommended | Japanese name | `トヨタ自動車` |
| `market` | Optional | Market segment | `Prime` / `Standard` / `Growth` |
| `sector33` | Required | TSE 33 sector name (in Japanese, exactly as written by JPX) | `輸送用機器` |
| `size` | Recommended | Size segment. `-` or blank for non-TOPIX names | `TOPIX Core30` `TOPIX Mid400` `TOPIX Small 1` |
| `index_shares` | Recommended | **TOPIX number of shares for index calculation (the share count after the free-float weight, cap and transition factor have been applied)**. Blank for non-TOPIX names | `12345678900` |

- How to build: `python tools\export_jpx_master.py --apply` (exports the latest classification rows from `master_of_index` in ffw-edinet's `topix_index.db`. At least once a month).
  Column names are located with PRAGMA, so differences between office and home are absorbed; if a column cannot be found, it prints the actual columns and stops.
  If public files are used instead, the JPX "List of TSE-listed Issues" (東証上場銘柄一覧; `data_j.xls`, monthly) fills everything except `index_shares`.
- **With reconciliation**: the weights from `index_shares × index price` are compared with the `topixweight_*.csv` of the same as-of date, and if the names that are off by more than 0.02%pt exceed 1%,
  `index_shares` is not exported (only sector, size and Japanese name are). The home `topix_index.db` fell into this case (233 names were off,
  the sector column was empty and the names were in English). **The first thing to confirm is that the real DB at the office shows "Verdict OK"**.
- If `index_shares` is present for 500 or more names, EquityLab computes the **TOPIX weights every day as `index_shares × latest close`** (the bottom of the screen shows "Index shares × close").
  Without it, it falls back to `topixweight_*.csv` (rounded to 0.01% → residual allocated by market cap → corrected by price), and without that, to cap-weighting (rough).
- The reader is already implemented, and `python tests\basket_ref_master.py` checks it with a synthetic file (the weights are reproduced, and non-TOPIX names also get a sector).
- In the home DB, non-TOPIX names have no sector (the sector column is empty). If it is also empty in the office DB, add the TSE 33 sector for all listed names from the JPX "List of TSE-listed Issues".
- Caution: do not put the listed share count before the free-float adjustment into `index_shares` (the weights would tilt towards names with large controlling shareholders). After loading, confirm that the weights of the top 10 names match the JPX-published `topixweight` within 0.05%pt.

### 4-2. Others (R41. The reader is not implemented. Used on the jpfactor side)

| File | Columns | Frequency |
|---|---|---|
| `margin_YYYYMMDD.csv` | `code, margin_buy_shares, margin_sell_shares, publish_date` | Weekly (the Friday figures are published on the evening of the following Tuesday. **Always carry the publication date**) |
| `foreign_own_YYYY.csv` | `code, fiscal_year_end, foreign_pct, publish_date` | Annual (annual securities report) |

### 4-3. Delisted names and constituent history (R21, R29)

- **Registering delisted names** can be done with the existing `C:\BloombergDB\scripts\add_delisted_from_topixdb.py --apply`
  (it adds names that appear only in the past history of `topix_index.db` to `securities` with `active=0`. No Bloomberg needed).
- **Fetching data for the registered delisted names is not implemented**. `ingest --universe` only covers `active=1`, so
  processing is needed to pass the delisted codes to `ingest --tickers <code,…> --from <start>` (do it last, because it increases the number of unique securities).
- **The TOPIX constituent history (R29) is not implemented either**. Build the `index_membership` intervals (valid_from / valid_to) from the past master in `topix_index.db`
  (rows whose 規模2区分 column contains TOPIX). However, the home `topix_index.db` only has 33 month-end dates from 2025-07 to 2026-06.
  If anything earlier is needed, either rebuild the all-market version from the TSE historical data folder (`create_topix_db.py`),
  or try Bloomberg's `INDX_MWEIGHT_HIST` (date given with `END_DATE_OVERRIDE`). The latter is **unverified**
  (judge by whether specifying 2020-12-30 returns the roughly 2,180 names of that time. If it is the same as the current membership, the past is not being retrieved).

## 5. Conventions (breaking them silently corrupts validation)

1. **Store unadjusted raw data and adjust on read** (an invariant of BloombergDB). Existing cells are not re-fetched (gap-free, append-only).
2. **Store fundamentals and estimates with their announcement date**. Keep the value as first published and do not overwrite it with later revisions. Consumers use it from the business day after the announcement.
3. **Attributes (sector, size, membership) are not overwritten; they are accumulated with dates**. Do not apply the latest attributes to past dates.
4. **Market cap = unadjusted close × unadjusted shares**. `CUR_MKT_CAP` is for cross-checking it (names within a 1% difference: 99% or more).
5. **Even if `update` is run intraday, rows for an unfinalised day are not written** (do not remove the existing guard).
6. **Unify units in the DB**: amounts in yen, share counts in shares, ratios in %. Items that Bloomberg returns in millions are converted at ingestion, and which way they were stored is recorded in `field_catalog`.
7. When widening the fetch universe, mind the **Bloomberg monthly limit**. If it stops at `[LIMIT]` (exit code 3), re-running the same command after the limit has reset resumes where it left off. Adding delisted names increases the number of unique securities, so leave it until last.

## 6. Procedure for checking unverified fields (R25, R27, R21/R29)

Before adoption, put each item through the following 3 checks, one item at a time (details in `BBG_FACTOR_BUILD.md` §6). Reflect the result in `field_catalog` and in the "Status" column of §3 of this document.

1. **Compare with actual figures for 5 names**: Toyota 7203, Mitsubishi UFJ 8306, SoftBank Group 9984, Keyence 6861, and 1 small cap. Compare with the figures in the earnings release (kessan tanshin) and settle the unit (yen / millions of yen).
2. **No discontinuity across a split**: check per-share items on names that have split. Items that can be held as total amounts (`TOT_COMMON_EQY`, etc.) are held as total amounts.
3. **Whether the top / bottom 20 names** look sensible: the top by total assets / equity should be banks, insurers and other financials; the top by estimated dividend yield should be banks, trading companies and telecoms.

An item that returns values but does not reconcile is not adopted; add it, with the reason, to the ledger (unreliable fields) in `C:\Users\<user>\.claude\skills\bloomberg-field-quality`.

## 7. What EquityLab reads from where

| Item on screen | Function / file read | Related requirements |
|---|---|---|
| Prices, returns, volatility, β, correlation, performance | `scan_panel(close, adjust=True)` | R01–R03, R11 |
| ADV, %ADV, days to complete | `scan_panel(turnover)` | R04 |
| Market cap, size | `get_point(CUR_MKT_CAP)` | R05 |
| Spread, execution cost | `get_point(PX_BID / PX_ASK)` | R06 |
| Sector, size segment, Japanese name | `jpx_master` → `topixweight` → `get_point(INDUSTRY_SECTOR)`, in that order | R07, R10 |
| TOPIX weights (the basis for active, β and TE) | `jpx_master.index_shares` → `topixweight` → market cap, in that order | R07, R08 |
| Benchmarks | `get_series(TPX / NKY)` | R09 |
| PBR, PER, div yield, ROE | `get_point(PX_TO_BOOK_RATIO / PE_RATIO / EQY_DVD_YLD_IND)`, `fundamental_factors()` | R24 |

**Not implemented (to be built once the DB is complete)**

- Replace the factor tab with the jpfactor bundle (`exposures_latest.csv`). At present it is the 9 simple z-scores inside EquityLab, with neither orthogonalisation nor sector adjustment.
- Make risk the predicted value from factor covariance + specific risk (`factor_cov_annual.csv` `specific_risk.csv`). At present it is the sample covariance of the last 250 days. Switch once R42 is PASS (500 or more estimation days).
- Sector and factor comparison when Nikkei 225 is the benchmark (reading `nikkei_weight`). At present only β, TE and performance switch to Nikkei.

## 8. Order of work

Ordered so that the effect is large and the Bloomberg limit is not consumed. Check with `python tools\db_audit.py` after each stage.

`python tools\office_backfill.py` shows the stages below, and `--run <stage>` runs them (the default backfill start is 2014-01-01; change with `--from`).

| Stage | Work | What to run | Requirements passed | Effect on the limit |
|---|---|---|---|---|
| 1 | Attribute CSV, Japanese names | `tools\export_jpx_master.py --apply`, put the latest `topixweight` in `data\ref`, `scripts\fix_names_en.py --apply` | R07 R08 R10 | None for the CSV. Japanese names: about 3,700 requests on the first run |
| 2 | Quotes, shares and market cap (latest values) for all listed names | `ingest --universe --points --skip-prices` | R06 | Small (no new names) |
| 3 | Backfill prices, traded value and macro series | `ingest --rebuild-prices --from 2014-01-01`, `ingest --series --from 2014-01-01` | R20 R28 | Large number of data points. Several nights |
| 4 | Shares, market cap (monthly) and fundamentals for all listed names; estimates for TOPIX | `ingest --universe --skip-prices --facts --facts-from …` / `--fundamentals --fundamentals-from …`, `ingest --topix --skip-prices --estimates --estimates-from …` | R22 R23 R24 R26 | Medium |
| 5 | Check the 6 unverified items | `bloomberg\probe_bbg_fields.py` → add those that pass to `ingest.py` (in-house AI) | R25 R27 | Very small |
| 6 | Register delisted names → fetch → constituent history | `scripts\add_delisted_from_topixdb.py --apply` (registration only). Fetching and constituent history are not implemented (§4-3) | R21 R29 | **Increases unique securities. Do last** |
| 7 | Audit → `python build.py` in `C:\jpfactor` → validation (`BBG_FACTOR_BUILD.md` §10-4) | `tools\db_audit.py` | R42 | None |
| 8 | Switch EquityLab to reading the bundle (the not-implemented items in §7) | — | — | None |

Note on stage 3: `--rebuild-prices` re-fetches and replaces `prices_daily` (it writes to staging and swaps in on completion; existing data is untouched even if it stops midway).
If you normally run `scripts\nightly_rebuild_all.py`, changing its `D_FROM` and running that instead carries straight on through the split rebuild and the all-names reconciliation.
Which way to run it depends on the office's operating practice. **Including this stage, no command that calls Bloomberg has been run at home** (there is no terminal). The meaning of the flags was taken from the help of `ingest.py`.

Stages 1 and 2 plus the daily `update` get every P0 for EquityLab on its own to pass (R07's "98% of all listed" needs the sector for non-TOPIX names; §4-1). The factor model reaches practical accuracy after stage 3.

## 9. Example request to the in-house AI

```
Attached: DB_REQUIREMENTS.md (requirements) and db_audit.md (current judgement).
Environment: office PC, C:\BloombergDB (Bloomberg terminal connection available), PowerShell in VS Code, no pip/git.
Request: I want to fix the requirements that are FAIL in db_audit.md, in order from stage 1 of DB_REQUIREMENTS.md §8.
      First, for stage 2 (widening the coverage of R06, R22, R23 to all listed names), show me where in
      bloombergdb\ingest.py to change and how.
Conditions: Follow the conventions in §5. Do not add "Unverified" fields to ingest until they have passed the checks in §6.
      Do not use the EQY_FLOAT family. Do not overwrite or delete existing data (data\).
      After the change, confirm with python tools\db_audit.py that the relevant IDs become PASS.
```
