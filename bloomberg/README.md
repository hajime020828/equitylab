# Bloomberg data to add

EquityLab reads BloombergDB (`C:\BloombergDB`, its own repository). This folder lists what EquityLab would use next and
checks it on a terminal. It can only be run where the Bloomberg terminal is.

1. **Probe.** `python bloomberg\probe_wanted.py` asks the terminal for every series and field in `wanted.json`
   (read-only, five companies) and writes `probe_result.json`. Tickers marked "a guess" in `wanted.json` in particular
   need this; look them up with SECF if they fail.
2. **Look.** A field that answers is not thereby right. Compare the sample values with what you know, and keep
   `do_not_use` out (Bloomberg free float for Japanese shares is not reliable).
3. **Add to BloombergDB** (`bloombergdb\ingest.py`), only what passed:
   - series → a group in `SERIES_GROUPS`, then `--series`. EquityLab shows them without a change of code: the Market and
     Day pages read `wanted.json` and list every series BloombergDB holds.
   - `fundamental` → `FUND_FIELD_MAP`; `estimate` → `ESTIMATE_FIELD_MAP`; `point` → `POINT_NUM` / `POINT_TXT`.
     New columns of quarters already stored are not filled by the gap-free ingest: those need a backfill.
     EquityLab does not read these columns yet; `bbg.py` gets the code once they exist.
4. Send back `probe_result.json` (it holds a few public figures of five companies, no client data).
