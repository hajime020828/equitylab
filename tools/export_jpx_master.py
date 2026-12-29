r"""Export the attribute CSV for EquityLab from ffw's topix_index.db (TSE MasterOfIndex). No Bloomberg needed.

    python tools\export_jpx_master.py                 # DRY-RUN (only a summary of the contents and the reconciliation with the published weights)
    python tools\export_jpx_master.py --apply         # writes C:\BloombergDB\data\ref\jpx_master_YYYYMMDD.csv
    python tools\export_jpx_master.py --db "D:\path\topix_index.db" --out C:\tmp --apply

Output columns (docs\DB_REQUIREMENTS.md §4-1): code,name_jp,market,sector33,size,index_shares
  index_shares = the "number of shares for index calculation" (after FFW is applied) of TOPIX constituents
                 (rows whose 規模2区分 column contains "TOPIX"). Blank for non-TOPIX names.
  If the DB holds no sector, it is filled from the sector in data\ref\topixweight_*.csv (TOPIX constituents only).
Column names can differ by environment (office vs home), so the actual columns are located with PRAGMA.
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import sqlite3
import sys
import unicodedata

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_DB = r"C:\TOPIX\topix-ffw-edinet\data\topix_index.db"
MARKET = {"プライム": "Prime", "スタンダード": "Standard", "グロース": "Growth"}
_JP = re.compile(r"[^\x00-\x7f]")


def nfkc(s):
    return unicodedata.normalize("NFKC", str(s)).strip() if s is not None and s == s else ""


def norm_size(s1: str, s2: str) -> str:
    """規模1区分 value (Core30 / Large70 / Mid400 / Small 1 / Small 2 / Small) -> 'TOPIX Core30' form. Non-TOPIX is '-'."""
    if "TOPIX" not in s2.upper():
        return "-"
    s = s1.replace("TOPIX", "").strip()
    m = re.match(r"(?i)small\s*([12])?", s)
    if m:
        return "TOPIX Small" + (f" {m.group(1)}" if m.group(1) else "")
    return f"TOPIX {s}" if s else "TOPIX その他"


def pick(cols, *keys, exclude=()):
    for k in keys:
        for c in cols:
            if k in nfkc(c) and not any(x in nfkc(c) for x in exclude):
                return c
    return None


def export(db: str, ref: str, keep_shares: bool = False):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    cols = [r[1] for r in con.execute("PRAGMA table_info(master_of_index)").fetchall()]
    c = dict(
        date=pick(cols, "日付"), code=pick(cols, "銘柄コード"), name=pick(cols, "銘柄名"),
        market=pick(cols, "指数分類", "指数種類", exclude=("コード",)), sector=pick(cols, "業種区分", "業種", exclude=("コード",)),
        size1=pick(cols, "規模1区分", "規模1", exclude=("コード",)), size2=pick(cols, "規模2区分", "規模2", exclude=("コード",)),
        ish=pick(cols, "指数用株式数", exclude=("100", "追加")), px=pick(cols, "指数用株価終値", "基礎価格"),
    )
    miss = [k for k in ("date", "code", "size2", "ish") if not c[k]]
    if miss:
        raise SystemExit(f"master_of_index is missing required columns: {miss}\n  actual columns: {cols}")
    # Use the latest date among classification rows (dates on which 規模2区分 is populated). Daily rows can have NULL classification.
    asof = con.execute(f"SELECT MAX(`{c['date']}`) FROM master_of_index WHERE `{c['size2']}` IS NOT NULL").fetchone()[0]
    sel = ", ".join(f"`{v}` AS {k}" for k, v in c.items() if v)
    df = pd.read_sql(f"SELECT {sel} FROM master_of_index WHERE `{c['date']}`=?", con, params=(asof,))
    con.close()
    for k in c:
        if k not in df.columns:
            df[k] = None
    asof = re.sub(r"\D", "", str(asof))[:8]
    out = pd.DataFrame()
    code = df["code"].map(nfkc).str.upper()
    out["code"] = code.where(~((code.str.len() == 5) & code.str.endswith("0")), code.str[:4])
    name = df["name"].map(nfkc)
    out["name_jp"] = name.where(name.map(lambda s: bool(_JP.search(s))), "")
    out["market"] = df["market"].map(nfkc).map(lambda s: MARKET.get(s, s))
    out["sector33"] = df["sector"].map(nfkc)
    s2 = df["size2"].map(nfkc)
    out["size"] = [norm_size(a, b) for a, b in zip(df["size1"].map(nfkc), s2)]
    ish = pd.to_numeric(df["ish"], errors="coerce")
    out["index_shares"] = ish.where(s2.str.upper().str.contains("TOPIX") & (ish > 0))
    px = pd.to_numeric(df["px"], errors="coerce")

    # If sector / Japanese name are missing in the DB, fill them from the JPX published weight CSV (TOPIX constituents only)
    tw_files = sorted(glob.glob(os.path.join(ref, "topixweight_*.csv")))
    tw = None
    if tw_files:
        for enc in ("cp932", "utf-8-sig"):
            try:
                tw = pd.read_csv(tw_files[-1], encoding=enc, dtype=str).iloc[:, :6]
                break
            except Exception:
                continue
    if tw is not None:
        tw.columns = ["date", "name_jp", "code", "sector", "w", "size"]
        tw["code"] = tw["code"].str.strip().str.upper()
        tw = tw.drop_duplicates("code").set_index("code")
        sec_fb, nm_fb, sz_fb = out["code"].map(tw["sector"]), out["code"].map(tw["name_jp"]), out["code"].map(tw["size"])
        n_sec = int(((out["sector33"] == "") & sec_fb.notna()).sum())
        out["sector33"] = out["sector33"].where(out["sector33"] != "", sec_fb.fillna(""))
        out["name_jp"] = out["name_jp"].where(out["name_jp"] != "", nm_fb.fillna(""))
        # If the size segment is 'TOPIX Small' (no 1/2 distinction), use Small 1 / Small 2 from the published CSV
        out["size"] = [z if (isinstance(z, str) and s == "TOPIX Small") else s for s, z in zip(out["size"], sz_fb)]
    else:
        n_sec = 0
    out = out[out["code"] != ""].drop_duplicates("code")

    # Reconciliation: weights from index_shares × index price vs JPX published weights (for the same as-of date they should agree within the 0.01% rounding error)
    rep = [f"topix_index.db: {db}", f"as of {asof} · {len(out):,} names · with index_shares {int(out['index_shares'].notna().sum()):,}",
           f"with sector {int((out['sector33'] != '').sum()):,} (of which filled from the topixweight CSV {n_sec:,}) · with Japanese name {int((out['name_jp'] != '').sum()):,}",
           "size: " + ", ".join(f"{k} {v}" for k, v in out["size"].value_counts().items())]
    if tw is not None and px.notna().any():
        mv = (out["index_shares"] * px.reindex(out.index)).fillna(0)
        w = mv / mv.sum() * 100
        pub = pd.to_numeric(out["code"].map(tw["w"]).str.replace("%", "", regex=False), errors="coerce")
        both = pub.notna() & (w > 0)
        diff = (w - pub)[both]
        rep.append(f"Reconciliation with the published weights ({os.path.basename(tw_files[-1])}): {int(both.sum()):,} names · max |diff| {diff.abs().max():.4f}%pt · "
                   f"{int((diff.abs() > 0.006).sum())} names above 0.006%pt (published values are rounded to 0.01%; should be 0 if the as-of dates match)")
        top = w.sort_values(ascending=False).head(5)
        rep.append("Top 5: " + ", ".join(f"{out.loc[i, 'code']} {w[i]:.2f}% (published {pub[i]:.2f}%)" for i in top.index))
        tw_asof = re.sub(r"\D", "", os.path.basename(tw_files[-1]))[:8]
        n_bad = int((diff.abs() > 0.02).sum())
        # Same as-of date yet it does not match the published values = the index shares in this DB are not genuine (dummy / processed).
        # Using them as they are would be worse than the published CSV, so index_shares is not exported (force with --keep-shares).
        if tw_asof == asof and n_bad > max(5, 0.01 * int(both.sum())) and not keep_shares:
            out["index_shares"] = float("nan")
            rep.append(f"*** Verdict NG: for the same as-of date {n_bad} names are off by more than 0.02%pt → index_shares is NOT exported"
                       " (EquityLab keeps using the published weight CSV). Only sector, size and Japanese name are exported.")
        elif tw_asof == asof:
            rep.append("Verdict OK: consistent with the published weights. index_shares is exported.")
        else:
            rep.append(f"Verdict PENDING: the as-of dates differ (DB {asof} / published {tw_asof}), so the reconciliation is indicative only. index_shares is exported.")
    return out, asof, rep


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="topix_index.db → jpx_master_YYYYMMDD.csv")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--out", default=None, help="output folder (default = BloombergDB data\\ref)")
    ap.add_argument("--apply", action="store_true", help="actually write the file (without it: DRY-RUN)")
    ap.add_argument("--keep-shares", action="store_true", help="export index_shares even if the reconciliation with the published weights is NG")
    a = ap.parse_args()
    if not os.path.exists(a.db):
        raise SystemExit(f"topix_index.db not found: {a.db} (specify with --db)")
    from bloombergdb import config
    ref = os.path.join(config.data_root(), "ref")
    out, asof, rep = export(a.db, ref, a.keep_shares)
    print("\n".join(rep))
    print(out.head(5).to_string(index=False))
    if not a.apply:
        print("\n(DRY-RUN. Use --apply to write the file)")
        return
    dst = a.out or ref
    os.makedirs(dst, exist_ok=True)
    path = os.path.join(dst, f"jpx_master_{asof}.csv")
    out.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"\n→ {path}\n  EquityLab reads it automatically at the next start (python -m equitylab.server). Check: python tools\\db_audit.py")


if __name__ == "__main__":
    main()
