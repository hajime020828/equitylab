"""Check of the jpx_master_*.csv intake: python tests\ref_master.py
Puts a jpx_master synthesised from the current weights in a temp folder and checks that (1) the index_shares path
reproduces the same weights and (2) non-TOPIX stocks also get a sector and a Japanese name. Never writes to BloombergDB's data\ref."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
import pandas as pd

from equitylab.basket import engine
engine.CACHE_DIR = tempfile.mkdtemp(prefix="bl_cache_")      # do not pollute the production cache
d = engine.load()
base_bw, base_src = d.bw.copy(), d.bw_src
non = [i for i in range(d.N) if d.bw[i] == 0][:5]
tmp = tempfile.mkdtemp(prefix="bl_ref_")
with np.errstate(divide="ignore", invalid="ignore"):
    ish = np.where((d.bw > 0) & np.isfinite(d.px), d.bw / d.px * 1e13, np.nan)
df = pd.DataFrame(dict(code=d.code, name_jp=[f"JP name {c}" for c in d.code], market=d.segment,
                       sector33=[s if d.bw[i] > 0 else "Test Sector" for i, s in enumerate(d.sector)],
                       size=[s if s.startswith("TOPIX") else "-" for s in d.size], index_shares=ish))
df.to_csv(os.path.join(tmp, "jpx_master_20991231.csv"), index=False, encoding="utf-8-sig")
os.environ["EQUITYLAB_REF_DIR"] = tmp
d = engine.load()
print("before:", base_src, "→ after:", d.bw_src, d.tw_asof, "cache hit:", d.from_cache)
assert d.bw_src == "index_shares" and not d.from_cache
err = float(np.abs(d.bw - base_bw).max())
print("max |Δweight|:", err)
assert err < 1e-9
assert all(d.sector[i] == "Test Sector" and d.size[i] == "Non-TOPIX" for i in non), [(d.sector[i], d.size[i]) for i in non]
r = engine.analyze(dict(positions=[[c, float(w)] for c, w in zip(d.code, d.bw) if w > 0], unit="weight", notional=1e11))
print("replica:", {k: r["kpi"][k] for k in ("beta", "te", "active_share", "excess")})
assert r["kpi"]["te"] < 1e-6
print("OK")
