r"""Refresh the sector seed file: TSE-33 sector for every listed name, used for names that the JPX files in the
database's ref\ folder do not cover (see docs\MAINTENANCE.md, "Sector definitions").

    python tools\make_sector_seed.py data_j.csv                 # JPX "List of TSE-listed issues", saved as CSV
    python tools\make_sector_seed.py C:\jpfactor\data\master_snapshot.csv
    python tools\make_sector_seed.py data_j.csv --asof 20261130

Input: the monthly JPX file (東証上場銘柄一覧, data_j.xls) opened in Excel and saved as CSV, or jpfactor's master snapshot.
Columns are found by name: code (コード / Code), name (銘柄名 / CoName), market (市場・商品区分 / MktNm),
33-sector name (33業種区分 / S33Nm), size (規模区分 / ScaleCat).
Output: ref\sector33_seed_YYYYMMDD.csv in the EquityLab folder (code, sector33, name_jp, market, size). The newest file
by name is the one EquityLab reads; the running server picks it up at its next poll.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from equitylab.basket import engine
ALIASES = dict(code=["コード", "Code", "code"], name_jp=["銘柄名", "CoName", "name_jp"], market=["市場・商品区分", "MktNm", "market"],
               sector33=["33業種区分", "S33Nm", "sector33"], size=["規模区分", "ScaleCat", "size"])


def main():
    ap = argparse.ArgumentParser(description="Build ref\\sector33_seed_YYYYMMDD.csv")
    ap.add_argument("file")
    ap.add_argument("--asof", default=None, help="YYYYMMDD for the file name (default: the input file's modification date)")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    df = None
    for enc in ("utf-8-sig", "cp932"):
        try:
            df = pd.read_csv(a.file, dtype=str, encoding=enc)
            break
        except UnicodeDecodeError:
            continue
    if df is None:
        raise SystemExit("Could not read the file as UTF-8 or cp932 CSV")
    df.columns = [str(c).strip() for c in df.columns]
    col = {k: next((c for c in v if c in df.columns), None) for k, v in ALIASES.items()}
    if not col["code"] or not col["sector33"]:
        raise SystemExit(f"Need a code column and a 33-sector column; found {list(df.columns)}")
    code = df[col["code"]].astype(str).str.strip().str.upper()
    code = code.where(~((code.str.len() == 5) & code.str.endswith("0")), code.str[:4])
    out = pd.DataFrame(dict(code=code, sector33=df[col["sector33"]].astype(str).str.strip()))
    for k in ("name_jp", "market", "size"):
        out[k] = df[col[k]].astype(str).str.strip() if col[k] else ""
    out = out[out["code"].str.match(r"^[0-9A-Z]{4}$", na=False)].drop_duplicates("code")
    en = out["sector33"].map(engine.sector_en)
    unknown = sorted(set(out.loc[~en.isin(engine.TSE33) & (en != engine.NOT_CLASSIFIED), "sector33"]))
    n33, nnc = int(en.isin(engine.TSE33).sum()), int((en == engine.NOT_CLASSIFIED).sum())
    print(f"{len(out):,} names · TSE-33 sector for {n33:,} · not classified by JPX (ETF, REIT …) {nnc:,} · {out['sector33'].map(engine.sector_en)[en.isin(engine.TSE33)].nunique()} distinct sectors")
    if unknown:
        raise SystemExit(f"Sector names that engine.SECTOR_EN does not know: {unknown}\nJPX may have renamed a sector. Add the new name to SECTOR_EN in engine.py, then run this again. Nothing was written.")
    if n33 < 3000:
        raise SystemExit(f"Only {n33:,} names with a TSE-33 sector — expected about 3,700. Wrong file? Nothing was written.")
    asof = a.asof or dt.datetime.fromtimestamp(os.path.getmtime(a.file)).strftime("%Y%m%d")
    os.makedirs(os.path.join(HERE, "ref"), exist_ok=True)
    path = os.path.join(HERE, "ref", f"sector33_seed_{asof}.csv")
    out.to_csv(path, index=False, encoding="utf-8-sig")
    print(path)


if __name__ == "__main__":
    main()
