# EquityLab — English terminology

All user-facing text, comments and docs in this project are English. Use these terms so the screen, the report and the docs agree.
Register: concise, professional, sell-side equity trading desk. Labels are short noun phrases, sentence case ("Risk contribution", not "Risk Contribution"), no trailing periods on labels.

| Japanese | English |
|---|---|
| バスケット | Basket |
| ベンチ / ベンチマーク | Bench (toolbar label) / Benchmark |
| 銘柄 / 銘柄数 | name(s), stock(s) / # Names |
| 構成銘柄 | Holdings |
| 概要 / エクスポージャー / 流動性・コスト / リスク / パフォーマンス | Overview / Exposure / Liquidity & cost / Risk / Performance |
| エディタ / ビルダー | Editor / Builder |
| 業種 / 規模区分 / 市場区分 | Sector / Size segment / Market segment |
| アクティブ / アクティブシェア | Active / Active share |
| ウェイト / 株数 / 金額 / 想定元本 | Weight / Shares / Notional / Notional |
| グロス / ネット | Gross / Net |
| 買 / 売 | Buy / Sell |
| ロング側 / ショート側 | Long leg / Short leg |
| ロング − ショート スプレッド | Long − short spread |
| 超過リターン / 累積 / 期間リターン | Excess return / cumulative / Period return |
| 年率 | ann. |
| 推定ボラティリティ | Est. volatility |
| トラッキングエラー | Tracking error (TE) |
| ベータ / 相関 / 分散効果比 / 実効銘柄数 | Beta / Correlation / Diversification ratio / Effective N |
| 最大ドローダウン / ドローダウン | Max drawdown / Drawdown |
| リスク寄与 / 寄与度 / 期間寄与 | Risk contribution / Contribution / Period contribution |
| 要因分解 / 要因グループ | Attribution / Factor groups |
| スタイル / 業種(要因) / 銘柄固有 / 銘柄固有・その他 / 市場(ネット) | Style / Industry / Stock-specific / Specific & other / Market (net) |
| ファクター・エクスポージャー / ファクターリスク分解 | Factor exposure / Factor risk decomposition |
| 参考値 · 推定122日 | Indicative · 122d est. |
| 参加率 / 完了日数 | Participation / Days to complete |
| 執行コスト / スプレッド(半値) / マーケットインパクト(衝撃) | Execution cost / Half spread / Market impact |
| 流動化カーブ | Liquidation curve |
| 時価総額 / 加重平均 / 中央値 / 加重調和 | Mkt cap / Wtd avg / Median / wtd harmonic |
| 配当利回り | Div yield |
| 開く / 保存 / CSV 出力 / コピー / レポート / 全消去 / リセット | Open / Save / Export CSV / Copy / Report / Clear all / Reset |
| 等金額 / 時価総額加重 / 逆ボラティリティ | Equal weight / Cap-weighted / Inverse vol |
| 上限 / 下限 | Max / Min |
| 100株単位 | round lots of 100 |
| ユニバース / データ基準日 / 営業日 | Universe / Data as of / business days |
| 注意 / データなし | Note / No data |
| 月次 / 週次 / 合計 | Monthly / Weekly / Total |
| 前提と注意 | Assumptions & notes |
| 全期間 | All |
| 配当込み | Total return |

## Units and number formats

- Money: `¥1.23tn`, `¥45.6bn`, `¥7.8mn` (minus sign before the yen sign: `-¥7.8mn`). Never 億 / 兆 / 百万円.
- The engine now returns market cap and ADV in **JPY bn** (`universe.cols.mcap/adv`, `rows.mcap/adv`); notionals stay in JPY, shown as ¥mn in tables.
- Number locale `en-US`. Percent as `12.3%`, basis points as `bp`, percentage points as `pt`.
- Dates stay ISO (`2026-07-17`); chart axes `YY/MM`.

## Data values that are already English (returned by the engine)

- Company names: `name` is the English (Bloomberg) name; `universe.cols.name_jp` keeps the Japanese name for search only.
- Sectors: TSE-33 in English (e.g. `Banks`, `Electric Appliances`). Size: `TOPIX Core30` … `TOPIX Other`, `Non-TOPIX`. Missing: `Unknown`.
- Period labels: `1D 1W 1M 3M 6M YTD 1Y`. %ADV buckets: `<1%`, `1-5%`, …
- Benchmark groups: `Index`, `TOPIX size segments (synthetic)`, `Market segments (synthetic)`, `Sectors within TOPIX (synthetic)`, `Saved baskets`.
- Style factor names/descriptions: English (from `factor.LABEL_EN`).

## Japanese that must stay (it matches data, it is not UI text)

- `engine.SECTOR_EN` keys and `_SEP`; `server._NAME_RE` (basket file names may be Japanese); CSV header aliases in `server.read_basket` (`コード`, `株数`, `ウェイト`, `金額`); any parsing of Japanese source files in `tools\`.
