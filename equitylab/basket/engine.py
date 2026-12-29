"""BasketLab calculation engine.

Data is read only through BloombergDB's public functions (import bloombergdb); the schema is never touched directly.
The T×N panel is loaded into memory once at startup; every analysis after that is vectorised numpy (a few ms).
The panel is pickled under cache/ and the DB is not rescanned until it is updated.
"""
from __future__ import annotations

import bisect
import glob
import math
import os
import pickle
import re
import time

import numpy as np
import pandas as pd

from .. import config
from . import detail
from . import extras
from . import factor
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(config.DATA, "cache")
CACHE_VER = 8
ANN = 252.0
# Index-series benchmarks (BloombergDB series). (id, display name, whether TOPIX weights are used as the constituent weights)
INDEX_BENCH = [
    ("TPX Index", "TOPIX", True),
    ("TPXDDVD Index", "TOPIX Total Return", True),
    ("NKY Index", "Nikkei 225", False),
    ("NKYTR Index", "Nikkei 225 Total Return", False),
    ("MXJP Index", "MSCI Japan", False),
    ("TSEREIT Index", "TSE REIT Index", False),
]
BENCHES = [b_[0] for b_ in INDEX_BENCH]
SIZE_ORDER = ["TOPIX Core30", "TOPIX Large70", "TOPIX Mid400", "TOPIX Small 1", "TOPIX Small 2"]
FACTORS = [  # (key, display name, description)
    ("size", "Size", "log(market cap)"),
    ("value", "Value (B/P)", "1/PBR"),
    ("ey", "Earnings yield (E/P)", "1/PER"),
    ("dy", "Dividend yield", "indicated dividend yield"),
    ("mom", "Momentum", "12-1 month return"),
    ("vol", "Volatility", "60d realized vol"),
    ("beta", "Beta", "vs TOPIX, 120d"),
    ("liq", "Turnover", "log(ADV / market cap)"),
    ("quality", "Quality (ROE)", "latest quarterly ROE"),
]
OTHER_TOPIX, NON_TOPIX, UNKNOWN = "TOPIX Other", "Non-TOPIX", "Unknown"
# TSE 33 sector names (source data is Japanese) -> English. Keys are compared after removing separators.
SECTOR_EN = {
    "水産農林業": "Fishery, Agriculture & Forestry", "鉱業": "Mining", "建設業": "Construction", "食料品": "Foods",
    "繊維製品": "Textiles & Apparels", "パルプ紙": "Pulp & Paper", "化学": "Chemicals", "医薬品": "Pharmaceutical",
    "石油石炭製品": "Oil & Coal Products", "ゴム製品": "Rubber Products", "ガラス土石製品": "Glass & Ceramics Products",
    "鉄鋼": "Iron & Steel", "非鉄金属": "Nonferrous Metals", "金属製品": "Metal Products", "機械": "Machinery",
    "電気機器": "Electric Appliances", "輸送用機器": "Transportation Equipment", "精密機器": "Precision Instruments",
    "その他製品": "Other Products", "電気ガス業": "Electric Power & Gas", "陸運業": "Land Transportation",
    "海運業": "Marine Transportation", "空運業": "Air Transportation", "倉庫運輸関連業": "Warehousing & Harbor Transportation",
    "情報通信業": "Information & Communication", "卸売業": "Wholesale Trade", "小売業": "Retail Trade", "銀行業": "Banks",
    "証券商品先物取引業": "Securities & Commodity Futures", "保険業": "Insurance", "その他金融業": "Other Financing Business",
    "不動産業": "Real Estate", "サービス業": "Services",
}
NOT_CLASSIFIED = "Not in TSE-33"                          # ETFs, REITs, foreign listings: JPX gives them no sector
TSE33 = set(SECTOR_EN.values())
# Where a name's sector came from, best first. Shown on screen and checked by tools\check_contract.py.
SECTOR_SOURCES = [("jpx_master", "JPX master (ref\\jpx_master_*.csv)"), ("topix_csv", "JPX TOPIX weight file"), ("bundle", "factor bundle universe.csv"),
                  ("seed", "seed file shipped with BasketLab (ref\\sector33_seed_*.csv)"), ("bloomberg", "Bloomberg INDUSTRY_SECTOR (not TSE-33)"), ("none", "none")]
_SEP = str.maketrans("", "", "・･、,， 　")


def sector_en(s: str) -> str:
    """Japanese TSE-33 sector name -> English. Anything else (e.g. Bloomberg sector, already English) is returned as is."""
    k = str(s).translate(_SEP)
    return NOT_CLASSIFIED if k in ("その他", "-") else SECTOR_EN.get(k, s)


def _sector_fallbacks() -> dict:
    """code -> (Japanese TSE-33 sector, source) for names that neither JPX file covers. Two sources, best first:
    the factor bundle's universe.csv (rebuilt with the model), then the seed file shipped in BasketLab's own ref\\ folder
    (a dated snapshot of the JPX listing: new listings after its date are missing, sector changes are not reflected)."""
    out = {}
    seeds = sorted(glob.glob(os.path.join(config.REF, "sector33_seed_*.csv")))
    srcs = [(seeds[-1], "seed", "code", "sector33")] if seeds else []
    srcs.append((os.path.join(factor.bundle_dir(), "universe.csv"), "bundle", "Code", "S33Nm"))
    for path, src, ccol, scol in srcs:                      # later entries win: bundle overrides seed
        if not os.path.isfile(path):
            continue
        try:
            df = pd.read_csv(path, dtype=str, encoding="utf-8-sig", usecols=[ccol, scol])
        except Exception:
            continue
        for c, s_ in zip(df[ccol], df[scol]):
            if isinstance(c, str) and isinstance(s_, str) and s_.strip():
                c = c.strip().upper()
                out[c[:4] if len(c) == 5 and c.endswith("0") else c] = (s_.strip(), src)
    D.sector_seed = os.path.basename(seeds[-1]) if seeds else ""
    D.sector_fb = out                                     # kept so the sources can be compared (check_contract C17)
    return out


class Data:
    """All data held in memory. Attributes are filled in by load()."""


class Bench:
    """Benchmark. w = constituent weights (N, sum to 1; None for an index without weights), level = index level (T), R = daily returns (T-1)."""


D = Data()


# ───────────────────────── Load ─────────────────────────
def db():
    """The data-access module. Default `bloombergdb`; set env EQUITYLAB_DB_MODULE to the name of an adapter module
    that exposes the same functions (see docs\\DATA_CONTRACT.md) when the office database differs."""
    import importlib
    return importlib.import_module((os.environ.get("EQUITYLAB_DB_MODULE") or os.environ.get("BASKETLAB_DB_MODULE")) or "bloombergdb")


def data_root() -> str:
    """Root data directory of the database (reference CSVs live in <root>\\ref, shared baskets in <root>\\..\\baskets).
    Taken from <db module>.config.data_root(); env EQUITYLAB_DATA_ROOT overrides it."""
    if (os.environ.get("EQUITYLAB_DATA_ROOT") or os.environ.get("BASKETLAB_DATA_ROOT")):
        return os.environ.get("EQUITYLAB_DATA_ROOT") or os.environ["BASKETLAB_DATA_ROOT"]
    import importlib
    name = (os.environ.get("EQUITYLAB_DB_MODULE") or os.environ.get("BASKETLAB_DB_MODULE")) or "bloombergdb"
    try:
        return importlib.import_module(name + ".config").data_root()
    except ImportError:
        return db().config.data_root()


def ref_dir() -> str:
    """Location of the reference CSVs. Default is BloombergDB's data\\ref (override with env EQUITYLAB_REF_DIR)."""
    return (os.environ.get("EQUITYLAB_REF_DIR") or os.environ.get("BASKETLAB_REF_DIR")) or os.path.join(data_root(), "ref")


def _read_jpx_master(rdir: str) -> pd.DataFrame:
    """Attributes of all listed stocks: ref\\jpx_master_YYYYMMDD.csv (spec in docs\\DB_REQUIREMENTS.md §4-1). Empty if missing.
    Required column: code. Optional columns: name_jp / sector33 / size / index_shares (index share count after free-float adjustment)."""
    files = sorted(glob.glob(os.path.join(rdir, "jpx_master_*.csv")))
    empty = pd.DataFrame(columns=["code", "name_jp", "sector33", "size", "index_shares"])
    if not files:
        return empty
    df = None
    for enc in ("utf-8-sig", "cp932"):
        try:
            df = pd.read_csv(files[-1], encoding=enc, dtype=str)
            break
        except Exception:
            continue
    if df is None:
        return empty
    df.columns = [str(c_).strip().lower() for c_ in df.columns]
    if "code" not in df.columns:
        return empty
    for c_ in ("name_jp", "sector33", "size", "index_shares"):
        if c_ not in df.columns:
            df[c_] = None
    df = df[df["code"].notna()].copy()
    df["code"] = df["code"].str.strip().str.upper()
    df["index_shares"] = pd.to_numeric(df["index_shares"].astype(str).str.replace(",", "", regex=False), errors="coerce")
    df = df.drop_duplicates("code", keep="last")[["code", "name_jp", "sector33", "size", "index_shares"]]
    df.attrs["asof"] = os.path.basename(files[-1])[len("jpx_master_"):-4][:8]
    return df


def _read_topix_weights(rdir: str) -> pd.DataFrame:
    """TOPIX constituent-weight CSV published by JPX (data/ref/topixweight_*.csv, cp932). Empty if missing."""
    files = sorted(glob.glob(os.path.join(rdir, "topixweight_*.csv")))
    if not files:
        return pd.DataFrame(columns=["code", "name_jp", "sector", "w", "size"])
    df = None
    for enc in ("cp932", "utf-8-sig"):
        try:
            df = pd.read_csv(files[-1], encoding=enc, dtype=str)
            break
        except Exception:
            continue
    if df is None or df.shape[1] < 6:
        return pd.DataFrame(columns=["code", "name_jp", "sector", "w", "size"])
    df = df.iloc[:, :6]
    df.columns = ["date", "name_jp", "code", "sector", "w", "size"]
    df = df[df["code"].notna() & df["w"].notna()].copy()
    df["code"] = df["code"].str.strip()
    df["w"] = pd.to_numeric(df["w"].str.replace("%", "", regex=False), errors="coerce") / 100.0
    df["size"] = df["size"].fillna("").str.strip()
    df.attrs["asof"] = str(df["date"].iloc[0]) if len(df) else ""
    df.attrs["file"] = os.path.basename(files[-1])
    return df


def _build_raw() -> dict:
    b = db()

    uni = b.get_universe()
    tk_all = list(uni["ticker"])
    close = b.scan_panel(tk_all, "close", adjust=True)
    turn = b.scan_panel(tk_all, "turnover").reindex(index=close.index, columns=close.columns)
    tickers = list(close.columns)
    dates = [str(d)[:10] for d in close.index]
    uni = uni.set_index("ticker").reindex(tickers)

    ser = b.get_series(BENCHES)
    bench = ser.pivot(index="obs_date", columns="series_id", values="value")
    bench.index = [str(d)[:10] for d in bench.index]
    bench = bench.sort_index().reindex(dates).ffill().bfill()

    def pt(field):
        d = b.get_point(tickers, field)
        return [d.get(t) for t in tickers]

    def num(field):
        return pd.to_numeric(pd.Series(pt(field)), errors="coerce").to_numpy(dtype="float64")

    bid, ask = num("PX_BID"), num("PX_ASK")
    with np.errstate(invalid="ignore", divide="ignore"):
        spread = (ask - bid) / ((ask + bid) / 2) * 1e4
    spread[~(spread > 0)] = np.nan

    macro = {}
    try:                                                 # market / macro drivers for the scenario table
        ms = b.get_series(extras.MACRO_IDS)
        for sid, g in ms.groupby("series_id"):
            g = g.dropna(subset=["value"]).sort_values("obs_date")
            macro[sid] = ([str(d)[:10] for d in g["obs_date"]], [float(v) for v in g["value"]])
    except Exception:
        macro = {}

    ff = b.fundamental_factors()
    ff = ff.set_index("ticker").reindex(tickers) if len(ff) else pd.DataFrame(index=tickers)

    tw = _read_topix_weights(ref_dir())
    jm = _read_jpx_master(ref_dir())
    try:
        members = set(b.get_index_members("TPX Index"))
    except Exception:
        members = set()

    # Earnings announcements inside the price window (optional: a database without get_events simply shows no markers)
    events = {}
    try:
        ev = b.get_events(None, "earnings", start=dates[0])
        for t, d_, sub, v1, v2, note in zip(ev["ticker"], ev["event_date"], ev["subtype"], ev["val1"], ev["val2"], ev["note"]):
            events.setdefault(t, []).append((str(d_)[:10], str(sub or ""), v1, v2, str(note or "")))
    except Exception:
        events = {}

    return dict(
        ver=CACHE_VER, dates=dates, tickers=tickers, events=events,
        close=close.to_numpy(dtype="float64"), turn=turn.to_numpy(dtype="float64"),
        bench={k: bench[k].to_numpy(dtype="float64") for k in BENCHES if k in bench.columns},
        code=[str(c) if c else t.split(" ")[0] for c, t in zip(uni["sec_code"], tickers)],
        name_en=[n or "" for n in uni["name"]],
        name_jp=[n or "" for n in uni["name_jp"]] if "name_jp" in uni else [""] * len(tickers),
        segment=[s or "" for s in uni["segment"]],
        bbg_sector=[s or "" for s in pt("INDUSTRY_SECTOR")],
        mcap=num("CUR_MKT_CAP"), pbr=num("PX_TO_BOOK_RATIO"), per=num("PE_RATIO"),
        dy=num("EQY_DVD_YLD_IND"), spread=spread,
        roe=pd.to_numeric(ff.get("roe"), errors="coerce").to_numpy(dtype="float64") if "roe" in ff else np.full(len(tickers), np.nan),
        pbr_f=pd.to_numeric(ff.get("pbr"), errors="coerce").to_numpy(dtype="float64") if "pbr" in ff else np.full(len(tickers), np.nan),
        per_f=pd.to_numeric(ff.get("per"), errors="coerce").to_numpy(dtype="float64") if "per" in ff else np.full(len(tickers), np.nan),
        tw=tw, tw_asof=tw.attrs.get("asof", ""), members=members, jm=jm, jm_asof=jm.attrs.get("asof", ""),
        macro=macro,
    )


def _zscore(x: np.ndarray, ref: np.ndarray) -> np.ndarray:
    """Winsorise at 1-99% of the ref (= TOPIX constituents) distribution, then standardise. Missing values become 0 (neutral)."""
    v = x[ref & np.isfinite(x)]
    if len(v) < 30:
        return np.zeros_like(x)
    lo, hi = np.percentile(v, [1, 99])
    c = np.clip(x, lo, hi)
    v = np.clip(v, lo, hi)
    sd = v.std()
    z = (c - v.mean()) / sd if sd > 0 else np.zeros_like(x)
    return np.where(np.isfinite(z), np.clip(z, -3, 3), 0.0)


def sector_stats() -> dict:
    """How many names carry a TSE-33 sector and where the sectors came from (count and share of market cap)."""
    mc = np.where(np.isfinite(D.mcap), D.mcap, 0.0)
    tot = float(mc.sum()) or 1.0
    src = np.array(D.sector_src)
    is33 = np.array([s in TSE33 for s in D.sector])
    by = [dict(src=k, label=lab, n=int((src == k).sum()), mcap_pct=_r(float(mc[src == k].sum()) / tot * 100, 2)) for k, lab in SECTOR_SOURCES if (src == k).any()]
    other = sorted({s for s, ok in zip(D.sector, is33) if not ok})
    return dict(n=D.N, n33=int(is33.sum()), mcap33_pct=_r(float(mc[is33].sum()) / tot * 100, 2), by=by, non33=other[:20],
                not_classified=int(sum(1 for s in D.sector if s == NOT_CLASSIFIED)), seed=getattr(D, "sector_seed", ""))


def panel_key() -> str:
    """Fingerprint of the database and reference files. The pickled panel is reused while this is unchanged."""
    st = db().status()
    refs = sorted(glob.glob(os.path.join(ref_dir(), "topixweight_*.csv")) + glob.glob(os.path.join(ref_dir(), "jpx_master_*.csv")))
    return (f"{st.get('daily_latest')}_{st.get('daily_rows')}_{st.get('point_rows')}_"
            + "|".join(f"{os.path.basename(p)}:{int(os.path.getmtime(p))}" for p in refs[-4:]))


def data_key() -> str:
    """panel_key plus the factor bundle's timestamp: everything the running server holds in memory.
    The server polls this and reloads when it changes (see server.py --watch)."""
    meta = os.path.join(factor.bundle_dir(), "meta.json")
    seeds = sorted(glob.glob(os.path.join(config.REF, "sector33_seed_*.csv")))
    return (panel_key() + "#" + (str(int(os.path.getmtime(meta))) if os.path.isfile(meta) else "nobundle")
            + "#" + (f"{os.path.basename(seeds[-1])}:{int(os.path.getmtime(seeds[-1]))}" if seeds else "noseed"))


def version() -> str:
    """Short id of the data currently in memory (changes on every reload that picked up new data)."""
    import hashlib
    return hashlib.md5(str(getattr(D, "key", "")).encode("utf-8")).hexdigest()[:10]


def status() -> dict:
    """What is loaded and how old it is. `stale_bdays` counts weekdays from the data date to today (holidays not excluded)."""
    import datetime as _dt
    today = _dt.date.today()
    try:
        stale = int(np.busday_count(D.asof, today.isoformat()))
    except Exception:
        stale = None
    fm = factor.info()
    return dict(version=version(), asof=D.asof, loaded_at=getattr(D, "loaded_at", None), today=today.isoformat(), stale_bdays=stale,
                n=D.N, t=D.T, factor_last=fm.get("last") if fm.get("ok") else None, factor_stale=fm.get("stale") if fm.get("ok") else None)


def load(force: bool = False) -> Data:
    """BloombergDB → memory. Uses the cache if there is one (until the DB's last date / row count changes)."""
    t0 = time.time()
    key = panel_key()
    full_key = data_key()
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, "panel.pkl")
    raw = None
    if not force and os.path.exists(path):
        try:
            with open(path, "rb") as f:
                c = pickle.load(f)
            if c.get("key") == key and c["raw"].get("ver") == CACHE_VER:
                raw = c["raw"]
        except Exception:
            raw = None
    D.from_cache = raw is not None
    if raw is None:
        raw = _build_raw()
        with open(path, "wb") as f:
            pickle.dump({"key": key, "raw": raw}, f, protocol=pickle.HIGHEST_PROTOCOL)

    D.dates, D.tickers = raw["dates"], raw["tickers"]
    N, T = len(D.tickers), len(D.dates)
    D.N, D.T = N, T
    D.asof = D.dates[-1]
    P = pd.DataFrame(raw["close"]).ffill(limit=10)
    D.first_valid = P.notna().to_numpy().argmax(axis=0)          # first valid row of each stock
    D.px = P.iloc[-1].to_numpy()                                  # latest close (within the last 10 business days)
    Pv = P.to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        R = Pv[1:] / Pv[:-1] - 1.0
    R[~np.isfinite(R)] = np.nan
    D.R = R                                                       # (T-1)×N daily returns (NaN = no data)
    D.Pbt = P.ffill().bfill().to_numpy()                          # for the backtest (pre-listing rows filled with the first price = zero contribution)
    D.bench = raw["bench"]
    D.bench_R = {k: v[1:] / v[:-1] - 1.0 for k, v in D.bench.items()}

    turn = raw["turn"]
    D.events = raw.get("events") or {}                            # ticker -> [(date, period, actual EPS, expected EPS, time)]
    D.turn = np.asarray(turn, dtype="float64")                    # T×N daily turnover (JPY), for the single-stock view
    with np.errstate(invalid="ignore"), __import__("warnings").catch_warnings():
        __import__("warnings").simplefilter("ignore")
        D.adv20 = np.nanmean(turn[-20:], axis=0)
        D.adv60 = np.nanmean(turn[-60:], axis=0)
        D.vol60 = np.nanstd(R[-60:], axis=0, ddof=1) * math.sqrt(ANN)
        D.vol60[np.isfinite(R[-60:]).sum(axis=0) < 20] = np.nan
    D.adv20[~(D.adv20 > 0)] = np.nan

    def ret(k):
        if T <= k:
            return np.full(N, np.nan)
        with np.errstate(invalid="ignore", divide="ignore"):
            return Pv[-1] / Pv[-1 - k] - 1.0

    D.r1d, D.r1w, D.r1m, D.r3m, D.r6m, D.r1y = ret(1), ret(5), ret(21), ret(63), ret(126), ret(252)
    yi = next((i for i, d in enumerate(D.dates) if d[:4] == D.asof[:4]), 0)
    D.ytd_k = T - 1 - max(yi - 1, 0)
    D.rytd = ret(D.ytd_k)
    mk = min(252, T - 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        D.mom = Pv[-22] / Pv[-1 - mk] - 1.0 if T > 60 else np.full(N, np.nan)

    rb = D.bench_R.get("TPX Index")
    if rb is not None:
        W = min(120, len(rb))
        X, y = R[-W:], rb[-W:]
        m = np.isfinite(X)
        n = m.sum(axis=0)
        X0 = np.where(m, X, 0.0)
        yb = np.where(m, y[:, None], 0.0)
        with np.errstate(invalid="ignore", divide="ignore"):
            mx, my = X0.sum(0) / n, yb.sum(0) / n
            cov = (X0 * yb).sum(0) / n - mx * my
            var = (yb * yb).sum(0) / n - my * my
            D.beta = np.where((n >= 40) & (var > 0), cov / var, np.nan)
    else:
        D.beta = np.full(N, np.nan)

    D.code = raw["code"]
    D.code_ix = {c.upper(): i for i, c in enumerate(D.code)}
    D.segment = raw["segment"]
    D.mcap = raw["mcap"]
    D.pbr = np.where(np.isfinite(raw["pbr"]), raw["pbr"], raw["pbr_f"])
    D.per = np.where(np.isfinite(raw["per"]), raw["per"], raw["per_f"])
    D.pbr[~(D.pbr > 0)] = np.nan
    D.per[~(D.per > 0)] = np.nan
    D.dy, D.roe, D.spread = raw["dy"], raw["roe"], raw["spread"]

    # Attributes and benchmark weights. Priority:
    #   sector / size / Japanese name … jpx_master (all listed) > topixweight CSV (TOPIX only) > Bloomberg classification (English)
    #   TOPIX weights … jpx_master.index_shares × latest close (exact, tracks every day)
    #                   > topixweight CSV (rounded to 0.01% → residual allocated by market cap → drift-adjusted by price)
    #                   > cap-weighting of the TOPIX constituents (no free-float adjustment, crude)
    tw, jm = raw["tw"], raw.get("jm")
    twm = {r.code.upper(): r for r in tw.itertuples()} if len(tw) else {}
    jmm = {r.code: r for r in jm.itertuples()} if jm is not None and len(jm) else {}

    def _s(v):
        return "" if v is None or v != v else str(v).strip()

    bw, ish = np.zeros(N), np.zeros(N)
    fb = _sector_fallbacks()
    D.sector, D.size, D.name, D.name_jp, D.sector_src = [], [], [], [], []
    for i, c in enumerate(D.code):
        r, j = twm.get(c.upper()), jmm.get(c.upper())
        if r is not None:
            bw[i] = r.w if r.w == r.w else 0.0
        if j is not None and j.index_shares == j.index_shares and j.index_shares > 0:
            ish[i] = j.index_shares
        intpx = r is not None or ish[i] > 0 or D.tickers[i] in raw["members"]
        # Sector, best source first: JPX master > JPX TOPIX weight file > factor bundle > seed file > Bloomberg sector
        cands = [(_s(j.sector33) if j is not None else "", "jpx_master"), (_s(r.sector) if r is not None else "", "topix_csv"),
                 fb.get(c.upper(), ("", "")), (raw["bbg_sector"][i] or "", "bloomberg")]
        sv, ssrc = next(((v, s_) for v, s_ in cands if v), (UNKNOWN, "none"))
        D.sector.append(sector_en(sv))
        D.sector_src.append(ssrc)
        sz = (_s(j.size) if j is not None else "") or (_s(r.size) if r is not None else "")
        if sz == "TOPIX その他":                 # value written by tools\export_jpx_master.py
            sz = OTHER_TOPIX
        D.size.append(sz if sz.startswith("TOPIX") else (OTHER_TOPIX if intpx else NON_TOPIX))
        jp = raw["name_jp"][i] or (_s(j.name_jp) if j is not None else "") or (_s(r.name_jp) if r is not None else "")
        D.name.append(raw["name_en"][i] or jp or c)             # display name = English (Bloomberg); Japanese kept for search
        D.name_jp.append(jp)
    D.tw_asof = raw["tw_asof"]
    if (ish > 0).sum() >= 500:                       # index share counts available → exact every day from the latest close
        bw = ish * np.where(np.isfinite(D.px), D.px, 0.0)
        D.bw_src, D.tw_asof = "index_shares", raw.get("jm_asof", "")
    elif len(twm):
        zero = np.array([(c.upper() in twm) for c in D.code]) & (bw == 0) & np.isfinite(D.mcap)
        resid = max(0.0, 1.0 - bw.sum())
        if zero.any() and resid > 0:
            bw[zero] = resid * D.mcap[zero] / D.mcap[zero].sum()
        # Published weights are as of the reference date (e.g. 6/30). Drift them by price up to the latest date to get "current weights".
        asof_iso = f"{D.tw_asof[:4]}-{D.tw_asof[4:6]}-{D.tw_asof[6:8]}" if len(D.tw_asof) == 8 else ""
        if asof_iso and D.dates[0] <= asof_iso < D.asof:
            row = max(i for i, d_ in enumerate(D.dates) if d_ <= asof_iso)
            drift = D.Pbt[-1] / D.Pbt[row]
            bw = bw * np.where(np.isfinite(drift), drift, 1.0)
        D.bw_src = "topixweight_csv"
    else:  # no weight CSV in this environment: fall back to cap-weighting of the TOPIX constituents
        mem = np.array([t in raw["members"] for t in D.tickers]) & np.isfinite(D.mcap)
        if mem.any():
            bw[mem] = D.mcap[mem]
        D.bw_src = "mcap_proxy"
    D.bw = bw / bw.sum() if bw.sum() > 0 else bw
    D.in_topix = D.bw > 0
    # Daily returns of a "current-weight TOPIX" for ex-ante risk (aligned with the basket's fixed-weight assumption →
    # a perfect replica gets TE=0). The actual index series is used for the backtest display.
    D.rb_syn = np.where(np.isfinite(R), R, 0.0) @ D.bw if D.in_topix.any() else None

    ref = D.in_topix if D.in_topix.sum() > 100 else np.isfinite(D.mcap)
    with np.errstate(invalid="ignore", divide="ignore"):
        fx = dict(size=np.log(D.mcap), value=1.0 / D.pbr, ey=1.0 / D.per, dy=D.dy, mom=D.mom,
                  vol=D.vol60, beta=D.beta, liq=np.log(D.adv20 / D.mcap), quality=D.roe)
    D.Z = np.column_stack([_zscore(fx[k], ref) for k, _, _ in FACTORS])   # N×F
    D.fbench = D.Z.T @ D.bw

    def wins(x):
        """Clip to the 1st-99th percentile of the reference universe (TOPIX names). One stock up 40x would otherwise
        move a weighted average of returns by tens of points."""
        v = x[ref & np.isfinite(x)]
        if len(v) < 30:
            return x
        lo, hi = np.percentile(v, [1, 99])
        return np.clip(x, lo, hi)

    D.mom_w, D.r3m_w = wins(D.mom), wins(D.r3m)
    D.segment_k = [s or UNKNOWN for s in D.segment]

    def bagg(keys):
        out = {}
        for k_, v in zip(keys, D.bw):
            if v:
                out[k_] = out.get(k_, 0.0) + float(v)
        return out

    D.bagg = dict(sector=bagg(D.sector), size=bagg(D.size), segment=bagg(D.segment_k))
    D.Rfill = np.where(np.isfinite(R), R, 0.0)
    _build_benches()
    extras.build_macro(D, raw.get("macro"))
    D.key, D.loaded_at = full_key, time.strftime("%Y-%m-%d %H:%M:%S")
    factor.load(D)                                   # jpfactor bundle (None if missing → simple z-score display)
    D.load_sec = time.time() - t0
    D.universe_json = None
    return D


# ───────────────────────── Benchmarks ─────────────────────────
def _mk_bench(bid, name, group, w=None, level=None) -> Bench:
    """Passing w gives a benchmark with constituent weights (usable as the comparison for sector / factor / risk decomposition).
    Without level, the level is synthesised from prices as "current weights held throughout" (same assumption as the basket backtest)."""
    B = Bench()
    B.id, B.name, B.group, B.has_w = bid, name, group, w is not None
    B.w = B.rsyn = B.agg = B.fbench = None
    if w is not None:
        w = np.where(np.isfinite(w), w, 0.0)
        s = np.abs(w).sum()
        w = w / s if s > 0 else w
        B.w = w
        B.rsyn = D.Rfill @ w                                  # daily returns at fixed current weights (for ex-ante risk)
        nz = np.nonzero(w)[0]

        def agg(keys):
            out = {}
            for i in nz:
                out[keys[i]] = out.get(keys[i], 0.0) + float(w[i])
            return out

        B.agg = dict(sector=agg(D.sector), size=agg(D.size), segment=agg(D.segment_k))
        B.fbench = D.Z.T @ w
        if level is None:
            pT = D.Pbt[-1]
            level = D.Pbt @ np.where(pT > 0, w / pT, 0.0)
            if (w < 0).any():
                # A long-short basket as benchmark: its value (longs minus shorts) is near zero, so a ratio of values is
                # meaningless. Use profit and loss on the gross instead: 1 + (V_t - V_today) with today's gross = 1,
                # the same "return on gross" the basket's own net line uses.
                level = np.maximum(1.0 + level - level[-1], 1e-6)
    B.level = np.asarray(level, dtype="float64")
    with np.errstate(invalid="ignore", divide="ignore"):
        B.R = B.level[1:] / B.level[:-1] - 1.0
    B.R[~np.isfinite(B.R)] = 0.0
    return B


def _build_benches():
    bs = {}
    has_bw = D.in_topix.any()
    for bid, name, use_bw in INDEX_BENCH:
        if bid in D.bench:
            bs[bid] = _mk_bench(bid, name, "Index", D.bw if (use_bw and has_bw) else None, D.bench[bid])
    if "TPX Index" not in bs and has_bw:                      # no index series in this environment: synthesise from the constituents
        bs["TPX Index"] = _mk_bench("TPX Index", "TOPIX (synthetic)", "Index", D.bw)
    if has_bw:
        sz = np.array(D.size)
        core, large, mid = sz == "TOPIX Core30", sz == "TOPIX Large70", sz == "TOPIX Mid400"
        small = np.array([s.startswith("TOPIX Small") for s in D.size])
        for key, name, mask in [("t100", "TOPIX100", core | large), ("core30", "TOPIX Core30", core), ("large70", "TOPIX Large70", large),
                                ("mid400", "TOPIX Mid400", mid), ("t500", "TOPIX500", core | large | mid), ("small", "TOPIX Small", small)]:
            if mask.sum() >= 5:
                bs["syn:" + key] = _mk_bench("syn:" + key, name, "TOPIX size segments (synthetic)", np.where(mask, D.bw, 0.0))
        bs["syn:topix_eq"] = _mk_bench("syn:topix_eq", "TOPIX Equal Weight", "TOPIX size segments (synthetic)", D.in_topix.astype("float64"))
    live = np.isfinite(D.mcap) & np.isfinite(D.px)
    seg = np.array(D.segment_k)
    for key, name in [("Prime", "TSE Prime"), ("Standard", "TSE Standard"), ("Growth", "TSE Growth")]:
        mask = (seg == key) & live
        if mask.sum() >= 5:
            bs["seg:" + key] = _mk_bench("seg:" + key, f"{name} (cap-weighted)", "Market segments (synthetic)", np.where(mask, D.mcap, 0.0))
    if has_bw:
        sec = np.array(D.sector)
        for k_ in sorted(set(sec[D.in_topix]), key=lambda x: -D.bagg["sector"].get(x, 0.0)):
            mask = (sec == k_) & D.in_topix
            if mask.sum() >= 3:
                bs["sec:" + k_] = _mk_bench("sec:" + k_, k_, "Sectors within TOPIX (synthetic)", np.where(mask, D.bw, 0.0))
    D.benches = bs
    D.bench_list = [dict(id=b_.id, name=b_.name, group=b_.group, w=b_.has_w) for b_ in bs.values()]
    D.bcache = {}


def _basket_bench(spec: dict) -> Bench:
    """Turn a saved basket into a benchmark. spec = {key, name, unit, positions} (read and passed in by server)."""
    key = "basket:" + str(spec.get("key"))
    hit = D.bcache.get(key)
    if hit is not None:
        return hit
    w = np.zeros(D.N)
    unit = spec.get("unit", "weight")
    vals = []
    for row in spec.get("positions") or []:
        i = D.code_ix.get(norm_code(row[0])) if row else None
        if i is None or not np.isfinite(D.px[i]):
            continue
        try:
            v = float(str(row[1]).replace(",", "")) if len(row) > 1 and row[1] not in (None, "") else None
        except ValueError:
            v = None
        vals.append((i, v))
    if not vals:
        raise ValueError("The basket selected as benchmark has no valid names")
    eq = all(v is None for _, v in vals)
    for i, v in vals:
        w[i] += 1.0 if eq else (v or 0.0) * (D.px[i] if unit == "shares" else 1.0)
    if len(D.bcache) > 40:
        D.bcache.clear()
    B = D.bcache[key] = _mk_bench(str(spec.get("id") or key), str(spec.get("name") or "Basket"), "Saved baskets", w)
    B.id = str(spec.get("id") or key)
    B.cache_key = key
    return B


# ───────────────────────── JSON helpers ─────────────────────────
def _r(x, k=4):
    """float → rounded. NaN/inf become None (JSON null)."""
    if x is None:
        return None
    x = float(x)
    return round(x, k) if math.isfinite(x) else None


def _rl(a, k=4):
    """Round a 1-D sequence for JSON; NaN / inf / None become None. Vectorised: this runs on every column of every response."""
    try:
        x = np.asarray(a, dtype="float64")
    except (TypeError, ValueError):
        return [_r(v, k) for v in a]
    if x.ndim != 1:
        return [_r(v, k) for v in a]
    out = np.round(x, k)
    ok = np.isfinite(out)
    lst = out.tolist()
    if not ok.all():
        for i in np.nonzero(~ok)[0].tolist():
            lst[i] = None
    return lst


def universe() -> dict:
    """Column-oriented table of all stocks. Sent once so the client can screen / search / build instantly."""
    return dict(
        asof=D.asof, tw_asof=D.tw_asof, bw_src=D.bw_src, n=D.N, t=D.T, first_date=D.dates[0],
        version=version(), loaded_at=D.loaded_at, sectors=sector_stats(), dates=D.dates, benches=D.bench_list, size_order=SIZE_ORDER + [OTHER_TOPIX, NON_TOPIX],
        factors=[dict(key=k, name=n, desc=d) for k, n, d in FACTORS], fm=factor.info(),
        cols=dict(
            code=D.code, name=D.name, name_jp=D.name_jp, sector=D.sector, size=D.size, segment=D.segment,
            px=_rl(D.px, 1), mcap=_rl(D.mcap / 1e9, 2), adv=_rl(D.adv20 / 1e9, 4),          # JPY bn
            vol=_rl(D.vol60 * 100, 1), beta=_rl(D.beta, 2), spread=_rl(D.spread, 1),
            pbr=_rl(D.pbr, 2), per=_rl(D.per, 1), dy=_rl(D.dy, 2), roe=_rl(D.roe, 1),
            mom=_rl(D.mom * 100, 1), r1m=_rl(D.r1m * 100, 1), r3m=_rl(D.r3m * 100, 1),
            bw=_rl(D.bw * 100, 4),
        ),
    )


# ───────────────────────── Analysis ─────────────────────────
_CODE_RE = re.compile(r"^([0-9A-Za-z]{4,5})")


def norm_code(s) -> str:
    """'7203' / '72030' / '7203 JT Equity' / '7203.T' / '285A' → the DB's 4-character code."""
    s = str(s).strip().upper()
    m = _CODE_RE.match(s)
    if not m:
        return s
    c = m.group(1)
    if len(c) == 5 and c.endswith("0") and c[:4] in D.code_ix:
        c = c[:4]
    return c


def _group(keys, w, bagg, scale, order=None):
    """By category: basket / bench / active (= basket − bench × net ratio). bagg is pre-aggregated at load time."""
    agg, cnt = {}, {}
    for k, v in zip(keys, w.tolist()):
        agg[k] = agg.get(k, 0.0) + v
        cnt[k] = cnt.get(k, 0) + 1
    ks = set(agg) | set(bagg)
    rows = [dict(k=k, w=_r(agg.get(k, 0.0) * 100, 3), b=_r(bagg.get(k, 0.0) * 100, 3),
                 a=_r((agg.get(k, 0.0) - bagg.get(k, 0.0) * scale) * 100, 3), n=cnt.get(k, 0)) for k in ks]
    if order:
        pos = {k: i for i, k in enumerate(order)}
        rows.sort(key=lambda r: pos.get(r["k"], 99))
    else:
        rows.sort(key=lambda r: (-(r["a"] or 0), str(r["k"])))
    return rows


# Raw (not standardised) characteristics shown side by side for the basket and the benchmark:
# (key, label, unit, decimals, how). how: avg = weighted average, harm = weighted harmonic mean (for price multiples).
CHARS = [
    ("beta", "Beta, avg of stocks (120d)", "", 2, "avg"),
    ("bp", "B/P", "", 3, "inv_pbr"),
    ("pbr", "P/B", "x", 2, "harm"),
    ("ep", "E/P (earnings yield)", "%", 2, "inv_per"),
    ("per", "P/E", "x", 1, "harm"),
    ("dy", "Dividend yield", "%", 2, "avg"),
    ("roe", "ROE", "%", 1, "avg"),
    ("mom", "Momentum 12-1 (winsorised)", "%", 1, "avg"),
    ("r3m", "3-month return (winsorised)", "%", 1, "avg"),
    ("vol", "Volatility 60d (ann.)", "%", 1, "avg"),
    ("turn", "Turnover (ADV / mkt cap)", "%", 2, "avg"),
    ("mcap", "Mkt cap (wtd avg)", "jpy", 0, "avg"),
]


def _chars(idx, aw) -> dict:
    """Weighted characteristics of a set of names (weights aw >= 0, any scale). A name without a value for an item is
    left out of that item and the remaining weights are rescaled, so each number is the average over the names that have data.
    Price multiples use the weighted harmonic mean (= portfolio book or earnings over portfolio value); B/P and E/P are its inverse.
    Names with non-positive book value or earnings are excluded from P/B, P/E, B/P and E/P.
    Momentum and 3-month return are clipped to the 1st-99th percentile of TOPIX names before averaging. They are weighted
    by today's weights, so they sit above the index's own return over the same period (winners now weigh more)."""
    def wavg(x):
        m = np.isfinite(x)
        s = aw[m].sum()
        return float((aw[m] * x[m]).sum() / s) if s > 0 else float("nan")

    def wharm(x):
        m = np.isfinite(x) & (x > 0)
        den = (aw[m] / x[m]).sum()
        return float(aw[m].sum() / den) if m.any() and den > 0 else float("nan")

    def cover(x, pos=False):
        m = np.isfinite(x) & ((x > 0) if pos else True)
        t = aw.sum()
        return float(aw[m].sum() / t * 100) if t > 0 else float("nan")

    pbr, per, mcap = D.pbr[idx], D.per[idx], D.mcap[idx]
    with np.errstate(invalid="ignore", divide="ignore"):
        turn = D.adv20[idx] / mcap * 100
    ph, eh = wharm(pbr), wharm(per)
    val = dict(beta=wavg(D.beta[idx]), bp=1 / ph if ph == ph and ph > 0 else float("nan"), pbr=ph,
               ep=100 / eh if eh == eh and eh > 0 else float("nan"), per=eh, dy=wavg(D.dy[idx]), roe=wavg(D.roe[idx]),
               mom=wavg(D.mom_w[idx]) * 100, r3m=wavg(D.r3m_w[idx]) * 100, vol=wavg(D.vol60[idx]) * 100, turn=wavg(turn), mcap=wavg(mcap))
    cov = dict(beta=cover(D.beta[idx]), bp=cover(pbr, True), pbr=cover(pbr, True), ep=cover(per, True), per=cover(per, True), dy=cover(D.dy[idx]),
               roe=cover(D.roe[idx]), mom=cover(D.mom[idx]), r3m=cover(D.r3m[idx]), vol=cover(D.vol60[idx]), turn=cover(turn), mcap=cover(mcap))
    return dict(val=val, cov=cov)


def _bench_chars(BW) -> dict:
    """Characteristics of a benchmark's constituents, computed once per benchmark."""
    c = getattr(BW, "chars", None)
    if c is None:
        nz = np.nonzero(BW.w)[0]
        c = BW.chars = _chars(nz, np.abs(BW.w[nz]))
    return c


def _resolve_bench(req: dict):
    """(B, BW): the selected benchmark, and the benchmark used wherever constituent weights are needed
    (B itself when it has weights, otherwise TOPIX)."""
    if req.get("bench_basket"):
        B = _basket_bench(req["bench_basket"])
    else:
        B = D.benches.get(req.get("bench")) or D.benches.get("TPX Index") or next(iter(D.benches.values()))
    BW = B if B.has_w else (D.benches.get("TPX Index") if D.benches.get("TPX Index") is not None and D.benches["TPX Index"].has_w else None)
    if BW is None:                                       # no benchmark with weights at all in this environment (practically never)
        BW = _mk_bench("none", "(no weights)", "", np.zeros(D.N), B.level)
    return B, BW


def group_detail(req: dict) -> dict:
    """Constituents of one sector / size segment / market segment: every name the basket holds there plus every
    benchmark constituent, with basket weight, benchmark weight and active weight. req = analyze request + by + key."""
    req = leg_req(req)[0]
    by, key = req.get("by") or "sector", str(req.get("key") or "")
    keys = dict(sector=D.sector, size=D.size, segment=D.segment_k).get(by)
    if keys is None:
        raise ValueError("by must be sector, size or segment")
    B, BW = _resolve_bench(req)
    idx, notion, _unk = extras.parse(D, norm_code, req.get("positions"), req.get("unit", "shares"), float(req.get("notional") or 1e9))
    gross = float(np.abs(notion).sum())
    w = np.zeros(D.N)
    if gross > 0:
        w[idx] = notion / gross
    nscale = float(w.sum())
    sel = np.array([i for i in range(D.N) if keys[i] == key and (w[i] != 0 or BW.w[i] > 0)], dtype=int)
    if len(sel) == 0:
        return dict(by=by, key=key, bench=BW.name, rows=None, n=0)
    act = w[sel] - BW.w[sel] * nscale
    order = np.lexsort((-BW.w[sel], -np.abs(w[sel])))             # held names first (by weight), then benchmark weight
    s = sel[order]
    a = act[order]
    with np.errstate(invalid="ignore", divide="ignore"):
        bp = 1.0 / D.pbr[s]
    held = w[s] != 0
    return dict(
        by=by, key=key, bench=BW.name, n=len(s), n_held=int(held.sum()), n_bench=int((BW.w[s] > 0).sum()),
        w=_r(float(w[s].sum()) * 100, 3), b=_r(float(BW.w[s].sum()) * 100, 3), a=_r(float(a.sum()) * 100, 3),
        missed=_r(float(BW.w[s][~held].sum()) * 100, 3),             # benchmark weight in names not held
        rows=dict(code=[D.code[i] for i in s], name=[D.name[i] for i in s], sector=[D.sector[i] for i in s], size=[D.size[i] for i in s],
                  w=_rl(w[s] * 100, 3), bw=_rl(BW.w[s] * 100, 4), aw=_rl(a * 100, 3), mcap=_rl(D.mcap[s] / 1e9, 1), adv=_rl(D.adv20[s] / 1e9, 2),
                  beta=_rl(D.beta[s], 2), bp=_rl(bp, 3), dy=_rl(D.dy[s], 2), r1m=_rl(D.r1m[s] * 100, 1), r3m=_rl(D.r3m[s] * 100, 1),
                  mom=_rl(D.mom[s] * 100, 1), vol=_rl(D.vol60[s] * 100, 0)))


def trades(req: dict) -> dict:
    """Rebalance trade list (current holdings → target basket). See extras.trades."""
    return extras.trades(D, norm_code, analyze, req)


def optimize(req: dict) -> dict:
    """Long-only weight optimizer for the names in the request. See extras.optimize."""
    return extras.optimize(D, norm_code, req, _resolve_bench(req)[1])


def window(req: dict) -> tuple:
    """Rows (s, e) of the performance window.
    e = the last day on or before req["end"] (default: the latest day).
    s = the first day on or after req["start"]; without it, `period` business days before e (0 = the first day of the data).
    The window always spans at least two business days."""
    e = D.T - 1
    end = str(req.get("end") or "")
    if end:
        e = max(2, bisect.bisect_right(D.dates, end) - 1)
    start, period = str(req.get("start") or ""), int(req.get("period") or 0)
    s = bisect.bisect_left(D.dates, start) if start else (0 if period <= 0 else e - period)
    return max(0, min(s, e - 2)), e


LEG_VIEWS = ("long", "short", "lvs")


def leg_req(req: dict):
    """A long-short basket can be looked at one leg at a time: req["leg"] = long | short | lvs.
    Returns (request, legs). The request is the leg as a long-only basket in shares (the short leg is shown as if held long);
    for "lvs" it is the long leg with the short leg as its benchmark. legs = the summary of both legs from the whole basket.
    Without a leg view, or when the basket has only one side, the request comes back unchanged (leg dropped) and legs is None."""
    leg = req.get("leg")
    if leg not in LEG_VIEWS:
        return req, None
    full = _analyze(dict(req, leg=None))
    src, legs = full.pop("_sh", None), full.get("legs")
    if not legs or not src:
        return dict(req, leg=None), None

    def pos(sign):
        return [[c, abs(v)] for c, v in zip(*src) if v * sign > 0]

    out = dict(req, leg=None, positions=pos(-1 if leg == "short" else 1), unit="shares", at="")
    if leg == "lvs":
        sp = pos(-1)
        out["bench_basket"] = dict(key="leg:%x" % (hash(tuple(map(tuple, sp))) & 0xffffffffffff), id="leg:short", name="Short leg", unit="shares", positions=sp)
    return out, dict(legs, view=leg, win={k: full["win"][k] for k in ("based", "asof", "asof_i", "asof_early")})


def analyze(req: dict) -> dict:
    """Analysis of the basket in the request. With req["leg"] on a long-short basket: the analysis of that leg (see leg_req)."""
    r2, legs = leg_req(req)
    res = _analyze(r2)
    res.pop("_sh", None)
    if legs:
        res["win"].update(legs.pop("win"))               # a leg is analysed in shares: the weights date is that of the whole basket
        res["legs"] = legs
    return res


def _analyze(req: dict) -> dict:
    t0 = time.perf_counter()
    unit = req.get("unit", "shares")                     # shares | weight | jpy
    total = float(req.get("notional") or 1e9)            # notional when weights are given (JPY)
    part = min(1.0, max(0.005, float(req.get("part") or 0.10)))   # participation rate (of ADV)
    kimp = float(req.get("impact_k") if req.get("impact_k") is not None else 0.7)
    look = int(req.get("lookback") or 250)
    B, BW = _resolve_bench(req)
    s_row, e_row = window(req)                           # performance window (rows of D.dates); everything else is as of the latest day
    bname, bw_ = B.name, BW.w

    # ── Input → index / notional ──
    acc, unknown = {}, []
    for row in req.get("positions") or []:
        if not row:
            continue
        code = norm_code(row[0])
        v = row[1] if len(row) > 1 else None
        try:
            v = float(v) if v not in (None, "") else None
        except (TypeError, ValueError):
            v = None
        i = D.code_ix.get(code)
        if i is None or not np.isfinite(D.px[i]):
            if code:
                unknown.append(code)
            continue
        if i in acc:
            acc[i] = (acc[i] or 0) + (v or 0) if (acc[i] is not None or v is not None) else None
        else:
            acc[i] = v
    if not acc:
        return dict(empty=True, unknown=unknown, asof=D.asof)
    idx = np.fromiter(acc.keys(), dtype=int)
    val = np.array([np.nan if v is None else v for v in acc.values()], dtype="float64")
    px = D.px[idx]
    equal = not np.isfinite(val).any()
    if equal:
        val, unit = np.ones(len(idx)), "weight"
    val = np.where(np.isfinite(val), val, 0.0)
    if unit == "shares":
        notion = val * px
    elif unit == "jpy":
        notion = val.copy()
    else:
        s = np.abs(val).sum()
        notion = val / s * total if s > 0 else np.zeros_like(val)
    # at="start": the weights (or yen amounts) are those of the window's first day. The shares are fixed at that day's closes,
    # as for a basket built on that date, and valued at the latest closes from here on. A share count needs no date.
    # asof="YYYY-MM-DD": the same, on that day (the last business day on or before it) wherever the window starts. The part
    # of the window before that day is then a look-back with those shares, the part after it is what the basket did.
    a_row = None
    if unit != "shares" and req.get("asof"):
        a_row = min(D.T - 1, max(0, bisect.bisect_right(D.dates, str(req["asof"])) - 1))
    elif unit != "shares" and req.get("at") == "start":
        a_row = s_row
    based = a_row is not None
    if based:
        p0 = D.Pbt[a_row][idx]
        with np.errstate(invalid="ignore", divide="ignore"):
            notion = np.where(p0 > 0, notion / p0 * px, 0.0)
    keep = notion != 0
    idx, notion, px = idx[keep], notion[keep], px[keep]
    if len(idx) == 0:
        return dict(empty=True, unknown=unknown, asof=D.asof)
    shares = notion / px
    gross, net = float(np.abs(notion).sum()), float(notion.sum())
    w = notion / gross
    nscale = net / gross
    n = len(idx)
    aw = np.abs(w)

    # ── Liquidity & cost ──
    adv, spr, vol = D.adv20[idx], D.spread[idx], D.vol60[idx]
    with np.errstate(invalid="ignore", divide="ignore"):
        padv = np.abs(notion) / adv
    spr_f = np.where(np.isfinite(spr), spr, np.nanmedian(spr) if np.isfinite(spr).any() else 10.0)
    vol_f = np.where(np.isfinite(vol), vol, np.nanmedian(vol) if np.isfinite(vol).any() else 0.3)
    padv_f = np.where(np.isfinite(padv), padv, 0.0)
    imp_bps = kimp * (vol_f / math.sqrt(ANN)) * np.sqrt(padv_f) * 1e4       # square-root model (temporary impact)
    cost_bps = spr_f / 2 + imp_bps
    days = padv / part
    dmax = float(np.nanmax(days)) if np.isfinite(days).any() else 0.0
    nd = int(min(60, max(5, math.ceil(dmax)))) if dmax > 0 else 5
    ds = np.arange(0, nd + 1)
    cap = np.where(np.isfinite(adv), adv, 0.0) * part
    done = np.minimum(np.abs(notion)[None, :], ds[:, None] * cap[None, :]).sum(axis=1) / gross

    def day_to(q):
        k = np.nonzero(done >= q - 1e-12)[0]
        return int(ds[k[0]]) if len(k) else None

    edges = [0.01, 0.05, 0.10, 0.25, 0.50, 1.0]
    labels = ["<1%", "1-5%", "5-10%", "10-25%", "25-50%", "50-100%", ">100%"]
    bk = np.digitize(padv_f, edges)
    buckets = [dict(k=labels[j], n=int((bk == j).sum()), w=_r(aw[bk == j].sum() * 100, 2)) for j in range(len(labels))]

    # ── Risk (sample covariance, last `look` days) ──
    L = min(look, D.T - 1)
    Rb = D.R[-L:][:, idx]
    Rb = np.where(np.isfinite(Rb), Rb, 0.0)
    rp = Rb @ w                                            # daily return per unit of gross
    rb = (B.rsyn if B.rsyn is not None else B.R)[-L:]      # with constituent weights: fixed current weights (a replica gets TE=0)
    sd_p = float(rp.std(ddof=1))
    var_b = float(rb.var(ddof=1))
    cov_pb = float(np.cov(rp, rb, ddof=1)[0, 1]) if var_b > 0 else 0.0
    beta_p = cov_pb / var_b if var_b > 0 else float("nan")
    corr_pb = cov_pb / (sd_p * math.sqrt(var_b)) if sd_p > 0 and var_b > 0 else float("nan")
    te = float((rp - rb * nscale).std(ddof=1)) * math.sqrt(ANN)
    Xc = Rb - Rb.mean(axis=0)
    cw = Xc.T @ (Xc @ w) / (L - 1)                          # Σw without forming the n×n matrix
    var_p = float(w @ cw)
    rc = w * cw / var_p if var_p > 0 else np.zeros(n)        # risk contribution (sums to 1)
    sd_i = Xc.std(axis=0, ddof=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        div_ratio = float((aw * sd_i).sum() / math.sqrt(var_p)) if var_p > 0 else float("nan")

    top = np.argsort(-np.abs(rc), kind="stable")[: min(n, 24)]     # the names that drive the risk (weight alone says nothing in an equal-weight basket)
    Xt = Xc[:, top]
    st = Xt.std(axis=0, ddof=1)
    st[st == 0] = np.nan
    corr = (Xt.T @ Xt) / (L - 1) / np.outer(st, st)
    iu = np.triu_indices(len(top), 1)
    avg_corr = float(np.nanmean(corr[iu])) if len(top) > 1 else float("nan")
    scen = extras.scenarios(D, rp, rp - rb * nscale, rb, Rb, w, gross, L, bname)

    # ── Exposure ──
    sec = [D.sector[i] for i in idx]
    siz = [D.size[i] for i in idx]
    seg = [D.segment_k[i] for i in idx]
    bwi = bw_[idx]
    sectors = _group(sec, w, BW.agg["sector"], nscale)
    sizes = _group(siz, w, BW.agg["size"], nscale, order=SIZE_ORDER + [OTHER_TOPIX, NON_TOPIX])
    segs = _group(seg, w, BW.agg["segment"], nscale, order=["Prime", "Standard", "Growth"])
    rc_sec = {}
    for k, v in zip(sec, rc):
        rc_sec[k] = rc_sec.get(k, 0.0) + v
    for r in sectors:
        r["rc"] = _r(rc_sec.get(r["k"], 0.0) * 100, 2)
    fb = D.Z[idx].T @ w
    fbench = BW.fbench
    factors = [dict(key=k, name=nm, desc=ds_, p=_r(fb[j], 3), b=_r(fbench[j], 3), a=_r(fb[j] - fbench[j] * nscale, 3))
               for j, (k, nm, ds_) in enumerate(FACTORS)]
    act = np.zeros(D.N)
    act[idx] = w
    active_share = float(np.abs(act - bw_ * nscale).sum() / 2)

    # ── Backtest (current share counts held throughout, no rebalancing) ──
    W = e_row - s_row
    Pw = D.Pbt[s_row:e_row + 1][:, idx]
    V = Pw @ shares
    g0 = float(np.abs(Pw[0] * shares).sum())
    bt = 100.0 * (1.0 + (V - V[0]) / g0)
    bser = B.level[s_row:e_row + 1]
    bb = 100.0 * bser / bser[0]
    ex = bt - 100.0 - (bb - 100.0) * nscale                 # excess (pt)
    dd = (bt / np.maximum.accumulate(bt) - 1.0) * 100
    contrib = shares * (Pw[-1] - Pw[0]) / g0 * 100          # period contribution (%pt)
    # Long / short legs (only when both exist): each leg is indexed to 100, spread = long − short (pt)
    ls = None
    Lm, Sm = shares > 0, shares < 0
    if Lm.any() and Sm.any():
        VL, VS = Pw[:, Lm] @ shares[Lm], Pw[:, Sm] @ (-shares[Sm])
        if VL[0] > 0 and VS[0] > 0:
            il, is_ = 100.0 * VL / VL[0], 100.0 * VS / VS[0]
            sp = il - is_
            dsp = np.diff(sp)
            ls = dict(long=_rl(il, 3), short=_rl(is_, 3), spread=_rl(sp, 3),
                      long_ret=_r(il[-1] - 100, 2), short_ret=_r(is_[-1] - 100, 2), spread_last=_r(sp[-1], 2),
                      spread_max=_r(float(sp.max()), 2), spread_min=_r(float(sp.min()), 2),
                      spread_vol=_r(float(dsp.std(ddof=1)) * math.sqrt(ANN), 2) if len(dsp) > 2 else None,
                      long_gross=_r(float(VL[-1]), 0), short_gross=_r(float(VS[-1]), 0),
                      ratio=_r(float(VL[-1] / VS[-1]), 3) if VS[-1] > 0 else None)
    start_row = s_row
    short_hist = [D.code[i] for i in idx if D.first_valid[i] > start_row]

    def pret(k):
        if k is None or k <= 0 or e_row < k:
            return None, None
        Pk = D.Pbt[e_row - k][idx]
        gk = float(np.abs(Pk * shares).sum())
        b_ = B.level
        return ((float(V[-1]) - float(Pk @ shares)) / gk * 100 if gk > 0 else None,
                (b_[e_row] / b_[e_row - k] - 1) * 100 if b_ is not None else None)

    periods = []                                            # trailing returns up to the window's last day
    ytd_k = D.ytd_k if e_row == D.T - 1 else e_row - max(bisect.bisect_left(D.dates, D.dates[e_row][:4]) - 1, 0)
    for lab, k in [("1D", 1), ("1W", 5), ("1M", 21), ("3M", 63), ("6M", 126), ("YTD", ytd_k), ("1Y", 252)]:
        p_, b_ = pret(k)
        if p_ is not None:
            periods.append(dict(k=lab, p=_r(p_, 2), b=_r(b_, 2), a=_r(p_ - (b_ or 0) * nscale, 2)))
    fm = factor.analyze(D, idx, w, nscale, shares, BW, B, start_row, g0, ex, e_row)
    cp, cb = _chars(idx, aw), _bench_chars(BW)
    chars = [dict(key=k_, name=nm, unit=u_, d=dec, p=_r(cp["val"][k_], 4 if u_ != "jpy" else 0), b=_r(cb["val"][k_], 4 if u_ != "jpy" else 0),
                  cov=_r(cp["cov"][k_], 0)) for k_, nm, u_, dec, _how in CHARS]
    rbt = np.diff(bt) / bt[:-1]
    bt_vol = float(rbt.std(ddof=1)) * math.sqrt(ANN) if len(rbt) > 2 else float("nan")

    # ── Weighted-average KPIs ──
    def wavg(x):
        m = np.isfinite(x)
        return float((aw[m] * x[m]).sum() / aw[m].sum()) if m.any() and aw[m].sum() > 0 else float("nan")

    def wharm(x):
        m = np.isfinite(x) & (x > 0)
        return float(aw[m].sum() / (aw[m] / x[m]).sum()) if m.any() else float("nan")

    srt = np.sort(aw)[::-1]
    kpi = dict(
        n=n, n_long=int((notion > 0).sum()), n_short=int((notion < 0).sum()),
        gross=_r(gross, 0), net=_r(net, 0), long=_r(notion[notion > 0].sum(), 0), short=_r(notion[notion < 0].sum(), 0),
        eff_n=_r(1.0 / float((aw ** 2).sum()), 1), top5=_r(srt[:5].sum() * 100, 1), top10=_r(srt[:10].sum() * 100, 1),
        max_w=_r(srt[0] * 100, 2), beta=_r(beta_p, 3), vol=_r(sd_p * math.sqrt(ANN) * 100, 2), te=_r(te * 100, 2),
        corr=_r(corr_pb, 3), r2=_r(corr_pb ** 2, 3), var95=_r(1.645 * sd_p * gross, 0), var95_pct=_r(1.645 * sd_p * 100, 2),
        div_ratio=_r(div_ratio, 2), avg_corr=_r(avg_corr, 3), active_share=_r(active_share * 100, 1),
        padv_w=_r(wavg(padv) * 100, 2), padv_med=_r(float(np.nanmedian(padv)) * 100, 2) if np.isfinite(padv).any() else None,
        padv_max=_r(float(np.nanmax(padv)) * 100, 1) if np.isfinite(padv).any() else None,
        n_over=int((padv_f > part).sum()), days90=day_to(0.90), days100=day_to(1.0), day1=_r(done[1] * 100, 1),
        cost_bps=_r(float((aw * cost_bps).sum()), 2), spread_bps=_r(float((aw * spr_f / 2).sum()), 2),
        impact_bps=_r(float((aw * imp_bps).sum()), 2), cost_jpy=_r(float((np.abs(notion) * cost_bps).sum() / 1e4), 0),
        mcap_w=_r(wavg(D.mcap[idx]), 0), mcap_med=_r(float(np.nanmedian(D.mcap[idx])), 0),
        pbr=_r(wharm(D.pbr[idx]), 2), per=_r(wharm(D.per[idx]), 1), dy=_r(wavg(D.dy[idx]), 2), roe=_r(wavg(D.roe[idx]), 1),
        bt_ret=_r(bt[-1] - 100, 2), bench_ret=_r(bb[-1] - 100, 2), excess=_r(ex[-1], 2), mdd=_r(float(dd.min()), 2),
        bt_vol=_r(bt_vol * 100, 2), topix_cover=_r(float(bwi.sum()) * 100, 2), in_topix=int((bwi > 0).sum()),
    )

    # Both sides held: one line per leg (each leg as its own long-only basket) and the net book
    legs = None
    if Lm.any() and Sm.any():
        def leg_of(m_, ret):
            a_ = aw[m_] / aw[m_].sum()
            r_ = Rb[:, m_] @ a_
            pv = padv[m_]
            f_ = np.isfinite(pv)
            return dict(n=int(m_.sum()), notional=_r(float(np.abs(notion[m_]).sum()), 0), share=_r(float(aw[m_].sum()) * 100, 1),
                        beta=_r(float(np.cov(r_, rb, ddof=1)[0, 1]) / var_b, 3) if var_b > 0 else None,
                        vol=_r(float(r_.std(ddof=1)) * math.sqrt(ANN) * 100, 2),
                        padv=_r(float((a_[f_] * pv[f_]).sum() / a_[f_].sum()) * 100, 2) if f_.any() else None,
                        cost_bps=_r(float((a_ * cost_bps[m_]).sum()), 1), ret=ret)
        legs = dict(view="net", long=leg_of(Lm, ls["long_ret"] if ls else None), short=leg_of(Sm, ls["short_ret"] if ls else None),
                    net=dict(gross=kpi["gross"], notional=kpi["net"], beta=kpi["beta"], vol=kpi["vol"], ret=kpi["bt_ret"]))

    rows = dict(
        code=[D.code[i] for i in idx], name=[D.name[i] for i in idx], sector=sec, size=siz, segment=seg,
        side=[1 if v > 0 else -1 for v in notion], px=_rl(px, 1), shares=_rl(shares, 0), notional=_rl(notion, 0),
        w=_rl(w * 100, 3), bw=_rl(bwi * 100, 4), aw=_rl((w - bwi * nscale) * 100, 3),
        mcap=_rl(D.mcap[idx] / 1e9, 2), adv=_rl(adv / 1e9, 4), padv=_rl(padv * 100, 2), days=_rl(days, 2),
        spread=_rl(spr, 1), impact=_rl(imp_bps, 1), cost=_rl(cost_bps, 1), cost_jpy=_rl(np.abs(notion) * cost_bps / 1e4, 0),
        vol=_rl(vol * 100, 1), beta=_rl(D.beta[idx], 2), rc=_rl(rc * 100, 2),
        r1d=_rl(D.r1d[idx] * 100, 2), r1w=_rl(D.r1w[idx] * 100, 2), r1m=_rl(D.r1m[idx] * 100, 2), r3m=_rl(D.r3m[idx] * 100, 2),
        contrib=_rl(contrib, 3), pbr=_rl(D.pbr[idx], 2), per=_rl(D.per[idx], 1), dy=_rl(D.dy[idx], 2), roe=_rl(D.roe[idx], 1),
        bp=_rl(1.0 / D.pbr[idx], 3), ep=_rl(100.0 / D.per[idx], 2), mom=_rl(D.mom[idx] * 100, 1),
        turn=_rl(D.adv20[idx] / D.mcap[idx] * 100, 2),
    )
    res = dict(
        asof=D.asof, bench=B.id, bench_name=B.name, bench_w=BW.name, bench_has_w=B.has_w, bench_group=B.group, unit=unit, equal=equal, unknown=unknown, short_hist=short_hist,
        params=dict(part=part, impact_k=kimp, lookback=L, period=W),
        win=dict(start=D.dates[s_row], end=D.dates[e_row], ended=bool(e_row < D.T - 1), based=bool(based),
                 asof=D.dates[a_row] if based else None,                       # the day the weights hold on (None = the latest day)
                 asof_i=a_row - s_row if based and s_row < a_row <= e_row else None,   # its place inside the window, if it is inside
                 asof_early=bool(based and req.get("asof") and str(req["asof"]) < D.dates[0])),   # asked for a day before the data begins
        legs=legs, _sh=([D.code[i] for i in idx], shares.tolist()),
        kpi=kpi, rows=rows, sectors=sectors, sizes=sizes, segments=segs, factors=factors,
        buckets=buckets, liq_curve=dict(d=ds.tolist(), done=_rl(done * 100, 2)),
        bt=dict(dates=D.dates[s_row:e_row + 1], p=_rl(bt, 3), b=_rl(bb, 3), ex=_rl(ex, 3), dd=_rl(dd, 3), ls=ls),
        periods=periods, fm=fm, scen=scen, chars=chars,
        corr=dict(labels=[D.name[idx[j]] for j in top], codes=[D.code[idx[j]] for j in top],
                  m=[[_r(v, 2) for v in r] for r in corr]),
    )
    res["desc"] = detail.describe(res)
    res["ms"] = round((time.perf_counter() - t0) * 1000, 2)
    return res


# TOPIX-33 sector indices published by JPX (Bloomberg ids). Used in the stock panel when the database has the series;
# otherwise the sector line is the one synthesised from the constituents.
SECTOR_INDEX = {
    "Fishery, Agriculture & Forestry": "TPFISH Index", "Mining": "TPMINN Index", "Construction": "TPCONT Index", "Foods": "TPFOOD Index",
    "Textiles & Apparels": "TPTEXT Index", "Pulp & Paper": "TPPAPR Index", "Chemicals": "TPNCHM Index", "Pharmaceutical": "TPPHRM Index",
    "Oil & Coal Products": "TPOIL Index", "Rubber Products": "TPRUBB Index", "Glass & Ceramics Products": "TPGLAS Index",
    "Iron & Steel": "TPIRON Index", "Nonferrous Metals": "TPNMET Index", "Metal Products": "TPMETL Index", "Machinery": "TPMACH Index",
    "Electric Appliances": "TPELMH Index", "Transportation Equipment": "TPTRAN Index", "Precision Instruments": "TPPREC Index",
    "Other Products": "TPPROD Index", "Electric Power & Gas": "TPELEC Index", "Land Transportation": "TPLAND Index",
    "Marine Transportation": "TPMART Index", "Air Transportation": "TPAIR Index", "Warehousing & Harbor Transportation": "TPWARE Index",
    "Information & Communication": "TPCOMM Index", "Wholesale Trade": "TPWSAL Index", "Retail Trade": "TPRETL Index", "Banks": "TPNBNK Index",
    "Securities & Commodity Futures": "TPSECR Index", "Insurance": "TPINSU Index", "Other Financing Business": "TPFINC Index",
    "Real Estate": "TPREAL Index", "Services": "TPSERV Index",
}
_XTRA = {"key": None, "stock": {}, "sector": {}}          # per-name reads for the stock panel, dropped when the data reloads
_XTRA_MAX = 400


def _xtra():
    if _XTRA["key"] != getattr(D, "key", None):
        _XTRA.update(key=getattr(D, "key", None), stock={}, sector={})
    return _XTRA


def sector_index(sector: str):
    """Level of the official TOPIX-33 sector index on D.dates (np.ndarray), or None when the database has no such series."""
    x = _xtra()["sector"]
    if sector not in x:
        lv = None
        sid = SECTOR_INDEX.get(sector)
        try:
            if sid:
                g = db().get_series([sid]).dropna(subset=["value"])
                if len(g) >= 20:
                    s_ = pd.Series(g["value"].to_numpy(dtype="float64"), index=[str(d)[:10] for d in g["obs_date"]])
                    s_ = s_[~s_.index.duplicated(keep="last")].sort_index().reindex(D.dates).ffill()
                    if s_.notna().sum() >= 20 and s_.iloc[-1] > 0:
                        lv = s_.to_numpy()
        except Exception:
            lv = None
        x[sector] = lv
    return x[sector]


def stock_extra(i: int) -> dict:
    """What the stock panel shows beyond the in-memory panel, read for one name on demand and kept until the data reloads:
    daily open / high / low / close (split-adjusted) and volume on D.dates, quarterly results, consensus estimates,
    dividends and buybacks. Every piece is optional: a database without the function, or without rows for the name,
    gives None and the panel leaves that section out. The only other place that reads the database is _build_raw()."""
    x = _xtra()["stock"]
    t = D.tickers[i]
    if t in x:
        return x[t]
    b = db()
    out = dict(ohlc=None, fund=None, est=None, div=None, buyback=None)

    def iso(v):
        return str(v)[:10] if v is not None and v == v else None

    def num(v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return v if math.isfinite(v) else None

    def bars():
        p_ = b.get_prices([t], start=D.dates[0], adjust=True)
        p_ = p_.assign(date=[str(d)[:10] for d in p_["date"]]).drop_duplicates("date", keep="last").set_index("date").reindex(D.dates)
        cols = {k: pd.to_numeric(p_[k], errors="coerce").to_numpy(dtype="float64") for k in ("open", "high", "low", "close", "volume")}
        return cols if np.isfinite(cols["high"]).sum() >= 2 else None

    def fund():
        fd = b.get_fundamentals([t])
        keys = [k for k in ("sales", "eps", "ttm_eps", "net_income", "ebitda", "roe", "oper_margin", "bvps", "fcf") if k in fd.columns]
        return [dict(per=iso(r["period_end"]), ann=iso(r["announce_date"]), **{k: num(r[k]) for k in keys})
                for r in fd.sort_values("period_end").to_dict("records")] or None

    def est():
        res = {}
        for fp in ("1BF", "2BF"):
            e = b.get_estimates([t], fperiod=fp)
            if len(e):
                e = e.sort_values("date")
                keys = [k for k in ("best_eps", "best_sales", "best_tp", "best_rating", "num_rec", "num_eps") if k in e.columns]
                res[fp] = dict(dates=[iso(d) for d in e["date"]], **{k: [num(v) for v in e[k]] for k in keys})
        return res or None

    def events(typ):
        e = b.get_events([t], typ)
        return [dict(date=iso(r["event_date"]), ref=iso(r["ref_date"]), sub=str(r["subtype"] or ""), v=num(r["val1"]), note=str(r["note"] or ""))
                for r in e.sort_values("event_date").to_dict("records")] or None

    def safe(fn, *a):
        try:
            return fn(*a)
        except Exception:
            return None

    jobs = dict(ohlc=(bars,), fund=(fund,), est=(est,), div=(events, "dividend"), buyback=(events, "buyback"))
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:      # five independent reads; each opens its own connection
        fut = {k: ex.submit(safe, *j) for k, j in jobs.items()}
        out = {k: f.result() for k, f in fut.items()}
    if len(x) >= _XTRA_MAX:
        x.pop(next(iter(x)))
    x[t] = out
    return out


def stock_detail(req: dict) -> dict:
    """One name: price vs benchmark and sector, characteristics vs peers, style exposures, return split. See detail.stock."""
    return detail.stock(leg_req(req)[0])
