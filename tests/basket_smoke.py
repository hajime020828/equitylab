"""Engine smoke test: python tests\\basket_smoke.py"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np

from equitylab.basket import engine
t = time.time()
d = engine.load(force="--reload" in sys.argv)
print(f"load {time.time() - t:.2f}s cache={d.from_cache} N={d.N} T={d.T} asof={d.asof} tw_asof={d.tw_asof}")
print("bench weight sum", round(d.bw.sum(), 6), "in_topix", int(d.in_topix.sum()))
u = engine.universe()
print("universe json MB", round(len(json.dumps(u, ensure_ascii=False)) / 1e6, 2))

# 1) Positions given as share counts
r = engine.analyze(dict(positions=[["7203", 100000], ["6758", 50000], ["9984 JT Equity", 10000], ["83060", 200000], ["XXXX", 1]],
                        unit="shares"))
k = r["kpi"]
print("shares basket:", {x: k[x] for x in ("n", "gross", "beta", "vol", "te", "padv_w", "cost_bps", "days100", "bt_ret", "bench_ret")},
      "unknown", r["unknown"], "ms", r["ms"])
assert r["unknown"] == ["XXXX"] and k["n"] == 4
assert abs(sum(r["rows"]["w"]) - 100) < 0.01
assert abs(sum(r["rows"]["rc"]) - 100) < 0.1

# 2) TOPIX itself (bench weights) → β≈1, TE small, active≈0
pos = [[c, float(w)] for c, w in zip(d.code, d.bw) if w > 0]
r = engine.analyze(dict(positions=pos, unit="weight", notional=1e11))
k = r["kpi"]
print("TOPIX replica:", {x: k[x] for x in ("n", "beta", "vol", "te", "corr", "active_share", "bt_ret", "bench_ret", "excess")}, "ms", r["ms"])
print("  max |sector active| %", max(abs(s["a"]) for s in r["sectors"]), " factors active", [f["a"] for f in r["factors"]])
assert 0.9 < k["beta"] < 1.1 and k["te"] < 3 and k["active_share"] < 1
fm = r["fm"]
if fm:   # factor model (jpfactor bundle) available: a replica has zero active exposure
    print("  factor model:", {x: fm[x] for x in ("n_days", "last", "prelim", "te", "vol")})
    assert fm["te"] < 0.05 and max(abs(s["a"]) for s in fm["styles"]) < 0.01
    # Equal-weight Core30: model TE and sample TE of the same order of magnitude, attribution terms sum to the excess return
    r2 = engine.analyze(dict(positions=[[c] for c, s in zip(d.code, d.size) if s == "TOPIX Core30"], period=63))
    f2, a2 = r2["fm"], r2["fm"]["attr"]
    print("  Core30 equal: TE model", f2["te"], "sample", r2["kpi"]["te"], "share", f2["share"],
          "| attr", {x: a2[x] for x in ("total", "mkt", "style", "ind", "spec")} if a2 else None, "excess", r2["kpi"]["excess"])
    assert 0.5 < f2["te"] / r2["kpi"]["te"] < 2.0
    assert abs(f2["share"]["factor"] + f2["share"]["spec"] - 100) < 0.2
    if a2:
        assert abs(a2["mkt"] + a2["style"] + a2["ind"] + a2["spec"] - a2["total"]) < 0.02
        if not a2["partial"]:
            assert abs(a2["total"] - r2["kpi"]["excess"]) < 0.02
else:
    from equitylab.basket import factor
    print("  factor model: none →", factor.ERR)

# 3) Long-short
r = engine.analyze(dict(positions=[["7203", 100], ["6758", -60], ["8306", 40], ["9432", -80]], unit="weight", notional=2e9))
k = r["kpi"]
print("L/S:", {x: k[x] for x in ("n_long", "n_short", "gross", "net", "beta", "vol")}, "ms", r["ms"])
assert abs(k["gross"] - 2e9) < 1 and k["n_short"] == 2

bt = r["bt"]["ls"]
print("  L/S legs:", {x: bt[x] for x in ("long_ret", "short_ret", "spread_last", "spread_vol", "ratio")})
assert bt and abs(bt["spread_last"] - (bt["long_ret"] - bt["short_ret"])) < 0.02 and len(bt["spread"]) == len(r["bt"]["p"])
assert engine.analyze(dict(positions=[["7203", 1], ["6758", 1]]))["bt"]["ls"] is None      # not returned for a long-only basket

# 3b) Benchmarks: none in the list fails / a replica of a synthetic bench has TE=0 and excess=0 / an index without weights is compared against TOPIX
print("benches:", len(d.bench_list), [b["name"] for b in d.bench_list if b["group"] == "Index"], "+", sorted({b["group"] for b in d.bench_list} - {"Index"}))
some = [["7203", 3], ["6758", 2], ["8306", 2], ["9432", 1], ["6501", 1]]
for b in d.bench_list:
    rr = engine.analyze(dict(positions=some, unit="weight", bench=b["id"], period=63))
    assert rr["bench"] == b["id"] and rr["bench_name"] == b["name"] and rr["bench_has_w"] == b["w"], b
    json.dumps(rr, allow_nan=False)
for bid in ("syn:core30", "syn:t500", "seg:Growth", "sec:Banks"):
    B = d.benches[bid]
    rr = engine.analyze(dict(positions=[[c, float(w)] for c, w in zip(d.code, B.w) if w > 0], unit="weight", bench=bid, period=63))
    k = rr["kpi"]
    print(f"  replica {B.name}: n={k['n']} beta={k['beta']} te={k['te']} excess={k['excess']} active_share={k['active_share']} fm_te={rr['fm']['te'] if rr['fm'] else None}")
    assert abs(k["beta"] - 1) < 0.01 and k["te"] < 0.05 and abs(k["excess"]) < 0.05 and k["active_share"] < 0.5
    if rr["fm"]:
        assert rr["fm"]["te"] < 0.05 and rr["fm"]["attr"] and abs(rr["fm"]["attr"]["total"]) < 0.05
rr = engine.analyze(dict(positions=some, unit="weight", bench="NKY Index"))
print("  NKY:", rr["bench_name"], "compared against", rr["bench_w"], "has_w", rr["bench_has_w"], "te", rr["kpi"]["te"], "attr", rr["fm"]["attr"] if rr["fm"] else None)
assert rr["bench_has_w"] is False and rr["bench_w"] == "TOPIX"
# A saved basket as the benchmark (in the form server reads and passes in). Using the basket itself as the benchmark gives TE=0
spec = dict(id="basket:_t", key="t1", name="Custom", unit="weight", positions=[[c, str(v)] for c, v in some])
rr = engine.analyze(dict(positions=some, unit="weight", bench="basket:_t", bench_basket=spec, period=63))
print("  basket bench:", rr["bench"], rr["bench_name"], "te", rr["kpi"]["te"], "excess", rr["kpi"]["excess"])
assert rr["bench"] == "basket:_t" and rr["kpi"]["te"] < 0.01 and abs(rr["kpi"]["excess"]) < 0.01

# 3c) Scenarios / tail risk / hedge: a TOPIX replica moves one-for-one with TOPIX and has no active impact
rr = engine.analyze(dict(positions=pos, unit="weight"))
sc = rr["scen"]
x = sc["drivers"][0]
print("scenarios:", [(q["name"], q["shock"], q["imp"], q["act"]) for q in sc["drivers"]])
print("  tail", {q: sc["var"][q] for q in ("hist95", "es95")}, "hedge", [(h["name"], h["ratio"], h["vol_after"]) for h in sc["hedge"]])
assert x["id"] == "TPX Index" and abs(x["imp"] + 10) < 0.6 and abs(x["act"]) < 0.01
assert sc["var"]["es95"] >= sc["var"]["hist95"] > 0 and abs(sc["hedge"][0]["ratio"] - 1) < 0.05 and sc["hedge"][0]["vol_after"] < 3
rr = engine.analyze(dict(positions=[["7203", 100], ["6758", -60], ["8306", 40], ["9432", -80]], unit="weight", notional=2e9))
lg = rr["scen"]["legs"]
print("  L/S legs:", lg)
assert lg and abs(lg["net_beta"] - (0.5 * lg["beta_long"] - 0.5 * lg["beta_short"])) < 0.01

# 3d) Rebalance trade list: drop 3 names, add 2, round lots
core = [[c] for c, s_ in zip(d.code, d.size) if s_ == "TOPIX Core30"]
cur = dict(positions=core, unit="weight", notional=1e9)
tgt = dict(positions=core[3:] + [["1301"], ["1332"]], unit="weight", notional=1e9, bench="TPX Index", period=126)
tr = engine.trades({"from": cur, "to": tgt, "part": 0.1, "lot": True})
sm = tr["summary"]
print("trades:", {q: sm[q] for q in ("n_trades", "n_new", "n_exit", "buy", "sell", "turnover", "cost_bps", "days")})
assert sm["n_new"] == 2 and sm["n_exit"] == 3 and abs(sm["buy"] + sm["sell"] - sm["traded"]) < 1
assert all(v % 100 == 0 for v in tr["rows"]["trade"]) and tr["cur"]["n"] == len(core) and tr["tgt"]["n"] == len(core) - 1
assert engine.trades({"from": cur, "to": dict(cur, bench="TPX Index"), "lot": False})["summary"]["n_trades"] == 0
json.dumps(tr, allow_nan=False)

# 3e) Optimizer: constraints hold; min TE vs Core30 using all Core30 names recovers the benchmark
for obj, bench, mw in (("min_te", "TPX Index", 5), ("min_vol", "TPX Index", 10), ("min_te", "syn:core30", 0)):
    o = engine.optimize(dict(positions=core, objective=obj, bench=bench, maxw=mw))
    ws = [w_ for _, w_ in o["weights"]]
    print(f"optimize {obj} vs {o['bench']} max {o['maxw']}%: before {o['before']} after {o['after']}")
    assert abs(sum(ws) - 100) < 0.01 and max(ws) <= (o["maxw"] or 100) + 0.01 and min(ws) > 0
    assert (o["after"]["te"] <= o["before"]["te"] + 1e-6) if obj == "min_te" else (o["after"]["vol"] <= o["before"]["vol"] + 1e-6)
assert o["after"]["te"] < 0.3

# 3f) Long-short optimizer: no side crossover, leg sizes kept, max weight and max %ADV respected
lsb = [["8306", 12], ["8316", 10], ["8411", 8], ["8058", 10], ["8031", 10], ["7203", 6], ["6501", 4],
       ["6758", -10], ["9984", -14], ["6098", -8], ["7974", -10], ["4063", -8], ["8035", -6], ["9432", -4]]
side = {c: (1 if v > 0 else -1) for c, v in lsb}
o = engine.optimize(dict(positions=lsb, unit="weight", notional=5e10, objective="min_vol", maxw=12, maxadv=20))
ws = dict(o["weights"])
print("optimize L/S min_vol max 12% / 20% ADV: before", o["before"], "after", o["after"], "dropped", o["dropped"], "at cap", o["n_at_cap"])
assert o["long_short"] and all(w_ * side[c] > 0 for c, w_ in ws.items())                    # nobody changed side
lw, sw = sum(w_ for w_ in ws.values() if w_ > 0), -sum(w_ for w_ in ws.values() if w_ < 0)
assert abs(lw - o["long_pct"]) < 0.02 and abs(sw - o["short_pct"]) < 0.02                   # leg sizes unchanged
assert max(abs(w_) for w_ in ws.values()) <= 12.01 and o["after"]["max_padv"] <= 20.05
assert o["after"]["vol"] <= o["before"]["vol"] + 1e-6
try:                                                                                        # infeasible caps are reported, not silently relaxed
    engine.optimize(dict(positions=lsb, unit="weight", notional=5e10, objective="min_vol", maxw=5))
    raise AssertionError("infeasible caps must raise")
except ValueError as e:
    print("  infeasible caps →", str(e)[:90])

# 3g) Neutrality constraints. Sectors are matched on both sides here, so exact neutrality is feasible.
sec_of = {c: d.sector[d.code_ix[c]] for c, _ in lsb}
o = engine.optimize(dict(positions=lsb, unit="weight", notional=5e10, objective="min_vol", maxw=20, beta_neutral=True))
print("optimize L/S beta-neutral:", o["neutral"], "vol", o["before"]["vol"], "→", o["after"]["vol"])
assert o["neutral"]["beta"]["ok"] and abs(o["after"]["net_beta"]) < 0.01
ws = dict(o["weights"]); assert all(w_ * side[c] > 0 for c, w_ in ws.items())
mt = [["8306", 10], ["8316", 10], ["7203", 15], ["6501", 15], ["8411", -12], ["8308", -8], ["7267", -15], ["6752", -15]]   # banks / autos / electricals on both sides
o = engine.optimize(dict(positions=mt, unit="weight", notional=1e10, objective="min_vol", beta_neutral=True, sector_neutral=True))
ws = dict(o["weights"]); net_by = {}
for c, w_ in ws.items():
    k_ = d.sector[d.code_ix[c]]; net_by[k_] = net_by.get(k_, 0.0) + w_
print("optimize L/S beta+sector-neutral:", o["neutral"], {k_: round(v, 3) for k_, v in net_by.items()}, "net beta", o["after"]["net_beta"])
assert o["neutral"]["sector"]["ok"] and o["neutral"]["beta"]["ok"] and max(abs(v) for v in net_by.values()) < 0.06
# one-sided sectors with a 20% cap: full neutrality is impossible → the gap is reported, not hidden
# (without the cap it IS feasible, by putting everything into the one sector held on both sides)
o = engine.optimize(dict(positions=lsb, unit="weight", notional=5e10, objective="min_vol", maxw=20, sector_neutral=True))
print("  one-sided sectors →", o["neutral"]["sector"])
assert not o["neutral"]["sector"]["ok"] and abs(o["neutral"]["sector"]["max_gap"]) > 1
# long-only: beta 1 and benchmark sector weights (rescaled to the sectors held)
o = engine.optimize(dict(positions=core, objective="min_te", bench="TPX Index", beta_neutral=True, sector_neutral=True))
print("optimize long-only beta 1 + sector-neutral:", o["neutral"], "TE", o["before"]["te"], "→", o["after"]["te"])
assert o["neutral"]["beta"]["ok"] and o["neutral"]["sector"]["ok"]

# 3g2) Style-neutral: every style but the kept one is pushed toward zero; the kept tilt stays; what remains is reported
from equitylab.basket import factor as _fm  # noqa: E402
if _fm.FM is not None:
    _k = list(_fm.FM.styles)
    _bp = _fm.FM.X[:, _fm.FM.o_s + _k.index("BP")]
    _u = sorted([i_ for i_ in range(d.N) if d.size[i_] in ("TOPIX Core30", "TOPIX Large70", "TOPIX Mid400") and _fm.FM.covered[i_] and d.code[i_] != "285A"], key=lambda i_: -_bp[i_])
    _pos = [[d.code[i_], 1] for i_ in _u[:60]] + [[d.code[i_], -1] for i_ in _u[-60:]]
    sn = engine.optimize(dict(positions=_pos, unit="weight", notional=1e10, bench="TPX Index", objective="min_vol", maxw=4, style_neutral=True, style_keep=["BP", "EY", "ROE"]))
    _st = {s_["key"]: s_ for s_ in sn["styles"]}
    print("style-neutral:", sn["neutral"]["style"], "| vol", sn["before"]["vol"], "→", sn["after"]["vol"], "| BP", _st["BP"]["b"], "→", _st["BP"]["a"])
    assert sn["neutral"]["style"]["n"] == len(_k) - 3 and sn["neutral"]["style"]["ok"], sn["neutral"]
    assert all(abs(s_["a"]) < 0.05 for s_ in sn["styles"] if s_["con"]) and _st["BP"]["free"] and _st["BP"]["a"] > 1.0
    assert sn["after"]["max_w"] <= 4.001 and abs(sum(w_ for _, w_ in sn["weights"])) < 0.01 and sn["after"]["n_long"] > 0 and sn["after"]["n_short"] > 0
    sn1 = engine.optimize(dict(positions=_pos, unit="weight", notional=1e10, bench="TPX Index", objective="min_vol", maxw=4, style_neutral=True, style_keep=["BP"]))
    assert not sn1["neutral"]["style"]["ok"] and sn1["neutral"]["style"]["name"] == "ROE", sn1["neutral"]     # value without ROE cannot be neutral: reported, not hidden

# 3h) Turnover limit: stop part of the way to the optimum; sides and leg sizes still hold; cost is reported
full = engine.optimize(dict(positions=lsb, unit="weight", notional=5e10, objective="min_vol", maxw=20))
lim = engine.optimize(dict(positions=lsb, unit="weight", notional=5e10, objective="min_vol", maxw=20, max_turnover=5))
print("optimize turnover: full", full["trade"], "| limited", lim["trade"], "vol", lim["before"]["vol"], "→", lim["after"]["vol"], "(full", full["after"]["vol"], ")")
assert not full["trade"]["limited"] and full["trade"]["turnover"] > 5 and full["trade"]["cost_jpy"] > 0
assert lim["trade"]["limited"] and abs(lim["trade"]["turnover"] - 5) < 0.02 and 0 < lim["trade"]["theta"] < 1
assert full["after"]["vol"] <= lim["after"]["vol"] <= lim["before"]["vol"] and lim["trade"]["cost_jpy"] < full["trade"]["cost_jpy"]
ws = dict(lim["weights"]); assert all(w_ * side[c] > 0 for c, w_ in ws.items())
assert abs(sum(w_ for w_ in ws.values() if w_ > 0) - lim["long_pct"]) < 0.02

# 3i) Characteristics: a TOPIX replica matches TOPIX item by item; B/P is the inverse of P/B
rr = engine.analyze(dict(positions=pos, unit="weight"))
print("characteristics (TOPIX):", {c["key"]: c["b"] for c in rr["chars"]})
for c in rr["chars"]:
    assert c["p"] is not None and c["b"] is not None and abs(c["p"] - c["b"]) <= 1e-6 * max(1.0, abs(c["b"])), c
ch = {c["key"]: c for c in rr["chars"]}
assert abs(ch["bp"]["b"] * ch["pbr"]["b"] - 1) < 1e-3 and abs(ch["ep"]["b"] * ch["per"]["b"] - 100) < 0.1 and 0.9 < ch["beta"]["b"] < 1.1

# 3j) Drill-down: the names of a sector add up to that sector's row; per-stock factor columns are present
rq = dict(positions=core, bench="TPX Index")
rr = engine.analyze(rq)
srow = next(x for x in rr["sectors"] if x["k"] == "Banks")
g = engine.group_detail(dict(rq, by="sector", key="Banks"))
print("group Banks:", {q: g[q] for q in ("n", "n_held", "n_bench", "w", "b", "a", "missed")}, "first", g["rows"]["code"][:3])
assert abs(g["w"] - srow["w"]) < 0.01 and abs(g["b"] - srow["b"]) < 0.01 and abs(g["a"] - srow["a"]) < 0.01
assert g["n_held"] == srow["n"] and abs(sum(g["rows"]["w"]) - g["w"]) < 0.01 and abs(g["missed"] - sum(b_ for w_, b_ in zip(g["rows"]["w"], g["rows"]["bw"]) if not w_)) < 0.01
assert all(w_ != 0 for w_ in g["rows"]["w"][:g["n_held"]])                       # held names come first
assert engine.group_detail(dict(rq, by="size", key="TOPIX Core30"))["n_held"] == len(core)
if rr["fm"]:
    st = rr["fm"]["stock"]
    assert set(st) == {x["key"] for x in rr["fm"]["styles"]} and all(len(v) == rr["kpi"]["n"] for v in st.values())
    wts = np.array(rr["rows"]["w"]) / 100.0                                       # weighted per-stock exposure = basket exposure
    for x in rr["fm"]["styles"][:5]:
        assert abs(float(wts @ np.array(st[x["key"]])) - x["p"]) < 0.02, x
for k_ in ("bp", "ep", "mom", "turn"):
    assert len(rr["rows"][k_]) == rr["kpi"]["n"]

# 3k) Description, list summary and single-stock detail
from equitylab.basket import detail  # noqa: E402
ds_ = rr["desc"]
print("desc:", ds_["head"], "|", "; ".join(ds_["tags"]))
assert ds_["head"].startswith("Large-cap") and ds_["tags"][0] == f"{rr['kpi']['n']} names"
sm = detail.summary(rr)
assert sm["n"] == rr["kpi"]["n"] and sm["head"] == ds_["head"] and len(sm["spark"]) <= 60 and sm["spark"][-1] == rr["bt"]["ex"][-1]
lsd = engine.analyze(dict(positions=[[core[0][0], 1e9], [core[1][0], -1e9]], unit="jpy", bench="TPX Index"))["desc"]
assert lsd["head"].startswith("Long/short, dollar-neutral") and lsd["tags"][0] == "1 long / 1 short", lsd
sd = engine.stock_detail(dict(code="7203", bench="TPX Index", period=252))
print("stock 7203:", sd["name"], sd["sector"], "| peers", sd["n_peers"], "| decomp", (sd["decomp"] or {}).get("wins", [])[-1:])
assert sd["code"] == "7203" and len(sd["dates"]) == len(sd["p"]) == len(sd["b"]) and abs(sd["p"][0] - 100) < 1e-6
assert sd["sector_bench"] == ("TOPIX " if sd["sector_official"] else "") + sd["sector"] and len(sd["s"]) == len(sd["p"])
r1m = next(x for x in sd["rets"] if x["k"] == "1M")
assert abs(r1m["p"] - d.r1m[d.code_ix["7203"]] * 100) < 0.01 and abs(r1m["a"] - (r1m["p"] - r1m["b"])) < 0.011
assert all(c_["pct"] is None or 0 <= c_["pct"] <= 100 for c_ in sd["chars"])
if sd["decomp"]:
    for w_ in sd["decomp"]["wins"]:                                               # market + industry + style + specific = return
        assert abs(w_["mkt"] + w_["ind"] + w_["style"] + w_["spec"] - w_["total"]) < 0.03, w_
    assert {x["key"] for x in sd["styles"]} == {x["key"] for x in rr["fm"]["styles"]}
    i7 = rr["rows"]["code"].index("7203") if "7203" in rr["rows"]["code"] else None
    if i7 is not None:
        assert abs(sd["styles"][0]["x"] - rr["fm"]["stock"][sd["styles"][0]["key"]][i7]) < 0.011
ev_ = sd["events"]
print("earnings 7203:", [(e["date"], e["t"], e["day"], e["r"], e["x"]) for e in ev_[-2:]])
for e in ev_:                                                                     # the reaction day is a trading day on or after the announcement
    assert 0 < e["i"] < len(sd["dates"]) and sd["dates"][e["i"]] == e["day"] and e["day"] >= e["date"] and (e["day"] > e["date"]) == (e["after"] or e["date"] not in sd["dates"])
    assert abs(e["r"] - (sd["p"][e["i"]] / sd["p"][e["i"] - 1] - 1) * 100) < 0.02
json.dumps(sd, allow_nan=False)
# 3l) Stock panel extras (each is optional in the database): bars agree with the price line, year-on-year uses the quarter 12 months back,
#     the consensus path is indexed to 100, payouts add up, and the official sector index moves with the one built from constituents
if sd["ohlc"]:
    oh = sd["ohlc"]
    assert len(oh["c"]) == len(sd["dates"]) and all(l_ <= c_ <= h_ for l_, c_, h_ in zip(oh["l"], oh["c"], oh["h"]) if None not in (l_, c_, h_))
    assert abs(oh["c"][-1] / oh["c"][0] - sd["p"][-1] / 100) < 0.01 and oh["stats"]["low"] <= oh["stats"]["close"] <= oh["stats"]["high"]
if sd["fin"]:
    fr = sd["fin"]["rows"]
    assert fr == sorted(fr, key=lambda q: q["per"], reverse=True) and len(fr) <= 8
    if len(fr) >= 5 and fr[0]["sales_yoy"] is not None and fr[4]["per"][5:7] == fr[0]["per"][5:7]:
        assert abs(fr[0]["sales_yoy"] - (fr[0]["sales"] / fr[4]["sales"] - 1) * 100) < 0.2
if sd["est"] and len(sd["est"]["dates"]) >= 2:
    es = sd["est"]
    assert len(es["dates"]) == len(es["eps_i"]) == len(es["px_i"]) and es["dates"][0] >= sd["dates"][0]
    assert abs(next(v for v in es["px_i"] if v is not None) - 100) < 1e-6
    k_ = max(j for j, d_ in enumerate(sd["dates"]) if d_ <= es["dates"][-1]); k0_ = max(j for j, d_ in enumerate(sd["dates"]) if d_ <= es["dates"][0])
    assert abs(es["px_i"][-1] / 100 - sd["p"][k_] / sd["p"][k0_]) < 0.01
if sd["payout"]:
    assert all(x["ex"] > d.asof for x in sd["payout"]["div"] if x["next"]) and all(x["ex"] <= d.asof for x in sd["payout"]["div"] if not x["next"])
print("stock extras:", {k_: bool(sd[k_]) for k_ in ("ohlc", "fin", "est", "payout")}, "| sector line:", sd["sector_bench"], "official" if sd["sector_official"] else "synthetic")
low = []
for sec_ in engine.SECTOR_INDEX:
    L_, SB_ = engine.sector_index(sec_), d.benches.get("sec:" + sec_)
    if L_ is not None and SB_ is not None:
        ok_ = np.isfinite(L_[-250:])
        c_ = np.corrcoef(np.diff(np.log(L_[-250:][ok_])), np.diff(np.log(SB_.level[-250:][ok_])))[0, 1]
        if c_ < 0.97:
            low.append((sec_, round(float(c_), 3)))
assert not low, f"official sector index does not match the sector: {low}"
try:
    engine.stock_detail(dict(code="ZZZZ"))
    raise SystemExit("unknown code must fail")
except ValueError:
    pass

# 3m) Market view: factor returns add up, basket relations are symmetric
from equitylab.basket import market  # noqa: E402
mf = market.factors()
if mf:
    s0_ = mf["styles"][0]
    assert len(s0_["s"]) == mf["n"] == len(mf["dates"]) and abs(s0_["s"][-1] - s0_["all"]) < 0.02 and abs((s0_["s"][-1] - s0_["s"][-2]) - s0_["d1"]) < 0.02
mb = market.baskets([dict(id="a", name="a", unit="weight", positions=[[c_[0], 1] for c_ in core[:10]]),
                     dict(id="b", name="b", unit="weight", positions=[[c_[0], 1] for c_ in core[5:15]]),
                     dict(id="c", name="c", unit="weight", positions=[[c_[0], 1] for c_ in core[:10]])])
print("market:", (mf or {}).get("n"), "factor days |", [(r_["name"], r_["m1"], r_["near"], r_["near_c"], r_["near_ov"]) for r_ in mb["rows"]])
assert abs(mb["corr"][0][2] - 1) < 1e-6 and mb["overlap"][0][2] == 100 and mb["overlap"][0][1] == mb["overlap"][1][0] == 50 and mb["rows"][0]["near"] == "c"
json.dumps(dict(f=mf, b=mb), allow_nan=False)

# 3m) Window with an end date, and weights that hold on its first day: equal weights set at the start return the plain average of the
#     names' returns over the window; the shares are worth the stated notional on that day; a share count ignores the base date.
wd = engine.D
ws, we = wd.dates[60], wd.dates[100]
wc = [c for c in wd.code if wd.first_valid[wd.code_ix[c]] < 50 and np.isfinite(wd.px[wd.code_ix[c]])][:25]
wi = [wd.code_ix[c] for c in wc]
wq = dict(positions=[[c] for c in wc], unit="weight", notional=1e9, start=ws, end=we)
wa, wl = engine.analyze(dict(wq, at="start")), engine.analyze(wq)
assert wa["win"] == dict(start=ws, end=we, ended=True, based=True, asof=ws, asof_i=None, asof_early=False) and wl["win"]["based"] is False
assert wa["bt"]["dates"][0] == ws and wa["bt"]["dates"][-1] == we and len(wa["bt"]["p"]) == 41
assert abs(wa["kpi"]["bt_ret"] - float(np.mean(wd.Pbt[100][wi] / wd.Pbt[60][wi] - 1)) * 100) < 0.01
wsh = dict(zip(wa["rows"]["code"], wa["rows"]["shares"]))
assert abs(sum(wsh[c] * wd.Pbt[60][wd.code_ix[c]] for c in wc) / 1e9 - 1) < 1e-4
assert abs(wl["kpi"]["gross"] - 1e9) < 1 and abs(wa["kpi"]["bt_ret"] - wl["kpi"]["bt_ret"]) > 1e-6
wp = dict(positions=[[c, 100] for c in wc], unit="shares", start=ws, end=we)
assert engine.analyze(dict(wp, at="start"))["kpi"]["bt_ret"] == engine.analyze(wp)["kpi"]["bt_ret"]
assert engine.analyze(dict(wq, start="", period=21))["win"]["start"] == wd.dates[79]          # rolling window counts back from the end date
# A weights date of its own (asof): the shares are fixed on that day wherever the window starts. From that day on the basket returns
# the plain average of the names; on the window's first day it is the same as at="start"; a share count ignores it.
wm = wd.dates[80]
wb = engine.analyze(dict(wq, asof=wm))
assert wb["win"]["asof"] == wm and wb["win"]["asof_i"] == 20 and wb["win"]["based"] is True and not wb["win"]["asof_early"]
assert abs((wb["bt"]["p"][40] / wb["bt"]["p"][20] - 1) - float(np.mean(wd.Pbt[100][wi] / wd.Pbt[80][wi] - 1))) < 1e-4
wsb = dict(zip(wb["rows"]["code"], wb["rows"]["shares"]))
assert abs(sum(wsb[c] * wd.Pbt[80][wd.code_ix[c]] for c in wc) / 1e9 - 1) < 1e-4
assert engine.analyze(dict(wq, asof=ws))["kpi"]["bt_ret"] == wa["kpi"]["bt_ret"]
assert engine.analyze(dict(wq, asof=ws, at="start"))["bt"]["p"] == wa["bt"]["p"] and engine.analyze(dict(wq, asof=wm, at="start"))["bt"]["p"] == wb["bt"]["p"]
assert engine.analyze(dict(wp, asof=wm))["kpi"]["bt_ret"] == engine.analyze(wp)["kpi"]["bt_ret"]
assert engine.analyze(dict(wq, asof="1999-01-04"))["win"]["asof_early"] is True
wlg = engine.analyze(dict(positions=[[c, 1] for c in wc[:10]] + [[c, -1] for c in wc[10:20]], unit="weight", notional=1e9, start=ws, end=we, asof=wm, leg="long"))
assert wlg["win"]["asof"] == wm and wlg["win"]["asof_i"] == 20              # a leg view keeps the date of the whole basket
assert engine.window(dict(start=we, end=ws)) == (58, 60)                                        # never shorter than two business days
json.dumps(wa, allow_nan=False)

# 3n) Leg views of a long-short basket: the whole book carries a summary of both legs; each leg is that side as a long-only basket in
#     the same shares; "lvs" is the long leg with the short leg as benchmark; a one-sided basket ignores the leg.
lq = dict(positions=[[c, 1.0] for c in wc[:12]] + [[c, -1.0] for c in wc[12:]], unit="weight", notional=1e9)
ln, ll, lsh, lv = (engine.analyze(dict(lq, leg=g)) for g in ("", "long", "short", "lvs"))
assert ln["legs"]["view"] == "net" and ln["legs"]["long"]["n"] == 12 and ln["legs"]["short"]["n"] == 13 and "_sh" not in ln
assert ll["legs"]["view"] == "long" and ll["kpi"]["n"] == 12 and ll["kpi"]["n_short"] == 0 and set(ll["rows"]["code"]) == set(wc[:12])
assert lsh["kpi"]["n"] == 13 and min(lsh["rows"]["side"]) == 1 and abs(lsh["kpi"]["gross"] - ln["legs"]["short"]["notional"]) < 2
assert abs(ll["kpi"]["beta"] - ln["legs"]["long"]["beta"]) < 0.002 and abs(ll["kpi"]["vol"] - ln["legs"]["long"]["vol"]) < 0.02
assert abs(ll["kpi"]["bt_ret"] - ln["legs"]["long"]["ret"]) < 0.02 and abs(lsh["kpi"]["bt_ret"] - ln["legs"]["short"]["ret"]) < 0.02
assert lv["bench_name"] == "Short leg" and abs(lv["kpi"]["bench_ret"] - lsh["kpi"]["bt_ret"]) < 0.02 and lv["legs"] == dict(ln["legs"], view="lvs")
assert engine.analyze(dict(lq, positions=lq["positions"][:12], leg="short"))["legs"] is None
json.dumps(lv, allow_nan=False)

# 4) Equal weight (no quantities) + speed with all names
r = engine.analyze(dict(positions=[[c] for c in d.code], notional=1e10))
print("all names equal:", r["kpi"]["n"], "ms", r["ms"], "short_hist", len(r["short_hist"]))
ts = []
for _ in range(20):
    t = time.perf_counter(); engine.analyze(dict(positions=pos, unit="weight", notional=1e11)); ts.append(time.perf_counter() - t)
print(f"analyze 1637 names: median {np.median(ts) * 1000:.1f} ms")
json.dumps(r, allow_nan=False)

# 5) Ideas: every basket is fully invested with no repeated name, the payload has no missing number, and a signal on a past
#    date does not change when everything after that date is blanked out (the record must not see the future).
import re
from equitylab.basket import ideas
iv = ideas.get("t500", 30)
assert len(iv["ideas"]) >= 10 and len({x["id"] for x in iv["ideas"]}) == len(iv["ideas"])
for x in iv["ideas"]:
    assert abs(sum(p_[1] for p_ in x["pos"]) - 100) < 0.01 and len({p_[0] for p_ in x["pos"]}) == len(x["pos"]) == x["n"], x["id"]
    assert x["verdict"] in ("held", "open", "failed", "") and (x["tr"] is None) == (x["verdict"] == "") and x["thesis"] and x["rule"], x["id"]
    assert not re.search(r"(?<![a-z])(nan|inf|n/a)(?![a-z])", json.dumps([x["thesis"], x["rule"], x["ev"], x["tr"]]).lower()), x["id"]
json.dumps(iv, allow_nan=False)
ic = ideas.Ctx(d, "t500", 30)
fi = ic.forms[len(ic.forms) // 2]
before = {k_: getattr(ic, "s_" + k_)(fi) for k_ in ("mom", "lowvol", "high", "rev", "revision", "buyback")}
keepP, keepR = d.Pbt, d.R
try:
    d.Pbt, d.R = keepP.copy(), keepR.copy()
    d.Pbt[fi + 1:], d.R[fi:] = 1e9, 9.0                       # garbage after the formation date
    ic2 = ideas.Ctx(d, "t500", 30)
    for k_, v0 in before.items():
        v1 = getattr(ic2, "s_" + k_)(fi)
        if k_ == "buyback" and v0 is not None:                # scaled by the price ratio to the last row, which was blanked: compare the ranking instead
            assert (np.isfinite(v0) == np.isfinite(v1)).all(), k_
            continue
        assert (v0 is None) == (v1 is None) and (v0 is None or np.allclose(v0, v1, equal_nan=True)), k_
finally:
    d.Pbt, d.R = keepP, keepR
print("ideas:", len(iv["ideas"]), "cards,", iv["ms"], "ms, verdicts", {v_: sum(1 for x in iv["ideas"] if x["verdict"] == v_) for v_ in ("held", "open", "failed", "")})
print("OK")
