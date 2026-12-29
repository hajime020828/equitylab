# BasketLab — maintenance

Written 2026-12-01. BasketLab itself has no moving parts beyond the server process, but it sits on inputs that go stale quietly. This file lists every one of them, how the app shows that it is stale, how often to refresh it, and how. Section 2 is the definition of "sector" in BasketLab.

Related: `docs\DATA_CONTRACT.md` (what the database must look like), `docs\DB_REQUIREMENTS.md` (coverage and depth), `README.md` (what each screen computes).

## 1. What needs upkeep

| Input | Goes stale when | How the app shows it | Refresh | How often |
|---|---|---|---|---|
| Market data (BloombergDB) | the daily ingest does not run | header date turns amber with "n business days old" | run the ingest (outside BasketLab); the server reloads by itself within about 2 minutes | daily |
| TOPIX weights `ref\topixweight_YYYYMMDD.csv` | JPX publishes a new month; constituents change | footer shows the file's date; `check_contract` C12 warns past 45 days | download the new JPX file into `<data root>\ref\` | monthly |
| Sector, size segment | a company changes sector or segment; a name lists or delists | Sector card shows "n of N names" if any name lacks a TSE-33 sector; `check_contract` C17 | section 2 below | monthly for TOPIX names (comes with the weight file); quarterly for the rest |
| Factor bundle | prices move on; the model is not rebuilt | footer shows the bundle date; cards show "Indicative" below 500 estimation days; note "model is n business days older than prices" | `python build.py` in `C:\jpfactor` | daily if used |
| Benchmark and driver series | a series stops updating | benchmark missing from the picker; scenario row missing; `check_contract` C05 / C06 | fix the ingest for that series | when C05 / C06 warns |
| Cost model coefficient (0.7) | never calibrated | report notes say so | fit to own execution data if available | once, then yearly |
| Basket library `data\baskets.db` | — | — | back up: copy the file, or `python -m equitylab.basket.store export DIR` | weekly, and before moving machines |
| Code | every change | — | `python tests\basket_smoke.py`, `python tests\basket_store_test.py`, then `git commit` | every change |

Calendar events worth a manual look, because they change sector, size or membership for many names at once:

- **TOPIX periodic review and size-segment reshuffle** (late October, effective end of October): Core30 / Large70 / Mid400 / Small membership changes. Arrives with the next monthly weight file.
- **Monthly TOPIX changes** (new listings, delistings, free-float weight revisions): arrive with the monthly weight file.
- **Market-segment transfers** (Prime / Standard / Growth): come from the database's universe table.
- **Nikkei 225 periodic review** (announced early March and early September): only matters to the factor model's `N225` style.

### Routine checks

```powershell
cd C:\BasketLab
python tools\check_contract.py      # interface, units, file dates, sector coverage → out\contract_check.md
python tools\db_audit.py            # coverage and depth                            → out\db_audit.md
python tests\basket_smoke.py               # numbers still tie out
python -m equitylab.basket.store list                # basket library
```

Run `check_contract.py` after anything changes on the database side. A new `WARN` is the signal that something in the table above needs attention.

## 2. Sector definitions

**Definition.** "Sector" in BasketLab is the **TSE 33-sector classification** (東証33業種) that JPX assigns to every listed company. One company has exactly one sector. ETFs, REITs and other non-company listings have none and are shown as `Not in TSE-33`. Sectors are displayed in English; the Japanese names in the source files are translated by the table `SECTOR_EN` in `equitylab\basket\engine.py`.

It is used for: the Sector card and its drill-down, sector active weights, sector risk contribution, the 33 sector benchmarks, the Builder's sector filter, sector-neutral optimisation, and the "largest exposure changes" on the Rebalance tab. The factor model's 33 industry factors use the same classification (from jpfactor's own master), so the two must agree: on 2026-12-01 they agreed for all 1,636 TOPIX names.

**Where a name's sector comes from**, best source first. The first source that has the name wins:

| # | Source | Covers | Kept current by |
|---|---|---|---|
| 1 | `<data root>\ref\jpx_master_YYYYMMDD.csv` (`sector33`) | all listed names | `tools\export_jpx_master.py` at the office |
| 2 | `<data root>\ref\topixweight_YYYYMMDD.csv` (4th column) | TOPIX constituents | the monthly JPX download |
| 3 | factor bundle `universe.csv` (`S33Nm`) | all names in jpfactor's master | rebuilding the bundle (its master is a static snapshot) |
| 4 | `C:\BasketLab\ref\sector33_seed_YYYYMMDD.csv` | all listed names as of the file's date | `tools\make_sector_seed.py` |
| 5 | Bloomberg `INDUSTRY_SECTOR` | anything left | — |

Source 5 is **not** TSE-33 (it gives ten broad groups such as `Consumer, Cyclical`). A name that falls through to it is put in the wrong bucket for every sector number above. The goal of maintenance is that no name reaches source 5. The state on 2026-12-01 at home: 3,694 of 3,694 names carry a TSE-33 sector — 1,636 from the TOPIX weight file (97.0% of market cap), 2,058 from the factor bundle. Before sources 3 and 4 were added, those 2,058 names (all non-TOPIX: most of Standard and Growth) were on Bloomberg sectors.

**The 33 sectors** (Japanese source name → name on screen):

| | | |
|---|---|---|
| 水産・農林業 → Fishery, Agriculture & Forestry | 鉱業 → Mining | 建設業 → Construction |
| 食料品 → Foods | 繊維製品 → Textiles & Apparels | パルプ・紙 → Pulp & Paper |
| 化学 → Chemicals | 医薬品 → Pharmaceutical | 石油・石炭製品 → Oil & Coal Products |
| ゴム製品 → Rubber Products | ガラス・土石製品 → Glass & Ceramics Products | 鉄鋼 → Iron & Steel |
| 非鉄金属 → Nonferrous Metals | 金属製品 → Metal Products | 機械 → Machinery |
| 電気機器 → Electric Appliances | 輸送用機器 → Transportation Equipment | 精密機器 → Precision Instruments |
| その他製品 → Other Products | 電気・ガス業 → Electric Power & Gas | 陸運業 → Land Transportation |
| 海運業 → Marine Transportation | 空運業 → Air Transportation | 倉庫・運輸関連業 → Warehousing & Harbor Transportation |
| 情報・通信業 → Information & Communication | 卸売業 → Wholesale Trade | 小売業 → Retail Trade |
| 銀行業 → Banks | 証券、商品先物取引業 → Securities & Commodity Futures | 保険業 → Insurance |
| その他金融業 → Other Financing Business | 不動産業 → Real Estate | サービス業 → Services |

Matching ignores the separators JPX uses inconsistently (`・`, `･`, `、`, spaces), so `電気･ガス業` and `電気・ガス業` are the same sector.

**What can go wrong, and what catches it**

- *A new listing outside TOPIX* is in none of sources 1–4 until the seed (or the master) is refreshed → it shows a Bloomberg sector. Caught by `check_contract` C17 ("n names fall back to Bloomberg sectors") and by the "n of N names" count on the Sector card.
- *A company changes sector.* JPX reassigns a handful a year. TOPIX names pick it up from the next monthly weight file. Non-TOPIX names keep the old sector until the seed or master is refreshed — nothing flags this, which is the reason for a quarterly refresh.
- *JPX renames a sector.* The new Japanese name is not in `SECTOR_EN`, so it would appear untranslated as a 34th sector. `tools\make_sector_seed.py` refuses to write a seed that contains an unknown sector name and tells you to add it to `SECTOR_EN`.
- *Sources disagree.* The priority order decides silently. If jpfactor's master and the JPX files drift apart, the Sector card and the factor model's industry attribution stop matching. `check_contract` C17 compares them on every name both cover and reports "n agree, m differ" with examples; more than five differences is a warning.

**Refreshing the seed** (covers all listed names; do it quarterly, and after the October review):

1. Download JPX's monthly list of listed issues (東証上場銘柄一覧, `data_j.xls`), open it in Excel and save it as CSV.
2. `python tools\make_sector_seed.py data_j.csv` → writes `ref\sector33_seed_YYYYMMDD.csv`. It prints how many names got a sector and stops without writing if a sector name is unknown or the file looks wrong.
3. `python tools\check_contract.py` → C17 should pass. The running server picks the new file up by itself.
4. `git add ref; git commit` — the seed is part of the repository so a fresh copy of BasketLab has sectors for every name from the first start.

At the office, `tools\export_jpx_master.py` (source 1) does the same job and also gives exact index shares; when it is in place the seed is only a safety net.

**Other classifications in the app**, for completeness: *size segment* (TOPIX Core30 / Large70 / Mid400 / Small 1 / Small 2, from the TOPIX weight file or the JPX master; everything else is `Non-TOPIX`) and *market segment* (Prime / Standard / Growth, from the database's universe table).

## 3. Known data anomalies (home database, 2026-12-01)

- **Kioxia (285A)**: 12-1 momentum +3,971%, 1-year return +2,089%, 20-day ADV ¥3.4tn. These are the values stored in the home BloombergDB; BasketLab only reports them. They distort any average they enter — the reason momentum and 3-month return are winsorised in the Characteristics table. Check the same name in the office database before trusting sector or factor numbers that include it.
- **History starts 2025-01-06** (375 days): the factor model is estimated on 122 days, and "All" performance is about 18 months.
- **Bid / ask quotes were stored on a market holiday** (as of 2026-07-20, Marine Day; prices end 2026-07-17). The spreads are several times too wide: median 13.7 bp for the 100 largest names, Toyota 15.5 bp (one tick is about 2 bp). The half-spread part of the cost estimate is overstated; market impact is not affected. `check_contract` C18 warns. Fix in the database: store `PX_BID` / `PX_ASK` from a snapshot taken during continuous trading.
- **Non-TOPIX names** have no quotes, no valuation ratios and no fundamentals in the home database; their cost estimate uses the basket's median spread.

## 4. After a change to the code

1. `python tests\basket_smoke.py` and `python tests\basket_store_test.py` must print `OK`.
2. If the screen or the report changed: `powershell -File tests\shots.ps1` and look at the PNGs; for the report, open `report.html?open=<basket>` and check that no page carries a `data-overflow` attribute.
3. `git add -A; git commit -F message.txt` (write the message to a file: PowerShell 5.1 mangles double quotes in `-m`).
4. Restart the server. Data changes do not need a restart; code changes do.
