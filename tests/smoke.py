"""Smoke test: python tests/smoke.py   (needs the archive database; no network, the server need not be running)

The first part checks the archive mode against itself; the last part runs BloombergDB alone in a separate process."""
from __future__ import annotations

import os
import sys

os.environ["EQUITYLAB_SOURCE"] = "archive"          # the default is BloombergDB; these checks compare against the archive

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from equitylab import collect  # noqa: E402
from equitylab import sources as S  # noqa: E402
from equitylab import stock  # noqa: E402

fails = []


def check(name: str, ok: bool, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
    if not ok:
        fails.append(name)


# splice: plain continuation, and a 2-for-1 split after the base ends
def base():
    return dict(d=["2026-01-05", "2026-01-06"], o=[100.0, 102.0], h=[101.0, 103.0], l=[99.0, 101.0], c=[100.0, 102.0],
                v=[1000, 1200], va=[1e5, 1.2e5], cf=[1.0, 1.0], src="A")


b = S.splice(base(), [("2026-01-06", 102.0, 103.0, 101.0, 102.0, 1200), ("2026-01-07", 103.0, 104.0, 102.0, 104.0, 900)])
check("splice appends later bars", b["d"][-1] == "2026-01-07" and b["c"] == [100.0, 102.0, 104.0] and len(b["cf"]) == 3)
b = S.splice(base(), [("2026-01-06", 51.0, 51.5, 50.5, 51.0, 2400), ("2026-01-07", 51.5, 52.0, 51.0, 52.0, 1800)])
check("splice rescales the base across a split", b["c"] == [50.0, 51.0, 52.0] and b["v"][:2] == [2000, 2400] and b["cf"][0] == 0.5, b)
b = S.splice(base(), [("2026-01-06", 102.0, 103.0, 101.0, 102.0, 1200)])
check("splice ignores a tail with nothing new", b["d"][-1] == "2026-01-06" and b["src"] == "A")

# parsers
check("number parsing", collect._num("1,234") == 1234 and collect._num("-") is None and collect._num("") is None)

# archive-backed checks
uni = stock.universe()
check("universe loads", len(uni) > 3000, len(uni))
d = stock.detail("7203")
cal, c = d["cal"], d["px"]["c"]
check("calendar is sorted and unique", cal == sorted(set(cal)))
check("every series is as long as the calendar", all(len(v) == len(cal) for v in list(d["px"].values()) + list(d["sd"].values()) if isinstance(v, list) and v and not isinstance(v[0], dict)))
i = cal.index("2021-09-29")                      # Toyota 5-for-1, ex-date
check("price is continuous across a split", c[i - 1] and c[i] and abs(c[i] / c[i - 1] - 1) < 0.1, (c[i - 1], c[i]))
ml = d["sd"]["m_long"]
before, after = [v for v in ml[i - 30:i] if v], [v for v in ml[i:i + 30] if v]
check("margin balance is continuous across a split", before and after and 0.4 < after[0] / before[-1] < 2.5, (before[-1:], after[:1]))
k = d["kpi"]
check("valuation is sane", k["per"] and 3 < k["per"] < 60 and k["pbr"] and 0.3 < k["pbr"] < 5 and 0 < k["dy"] < 0.1, (k["per"], k["pbr"], k["dy"]))
an = d["fin"]["annual"]
check("annual results are in order", [a["fy"] for a in an] == sorted(a["fy"] for a in an) and len(an) >= 5)
q = d["fin"]["quarterly"]
fy = [x for x in q if x["end"] > "2025-03-31" and x["end"] <= "2026-03-31"]
tot = next(a for a in an if a["fy"] == "2026-03-31")
check("four single quarters add up to the year", len(fy) == 4 and abs(sum(x["sales"] for x in fy) / tot["sales"] - 1) < 1e-6)
m = stock.detail("4586")
h = m["sd"]["holders"]
check("short total equals the open holders", abs(sum(x["ratio"] for x in h if x["active"]) - m["kpi"]["short_total"]) < 1e-6)
check("flag history intervals are ordered", all(f["start"] <= f["end"] for f in m["sd"]["flags"]["history"]))
e = stock.detail("1306")
check("an ETF builds without financials", e["kpi"]["per"] is None and any(v is not None for v in e["px"]["c"][-10:]))
try:
    stock.detail("0000")
    check("unknown code is rejected", False)
except ValueError:
    check("unknown code is rejected", True)


# technical indicators: the summary equals the last value of each series; known answers on simple inputs
from equitylab import screen  # noqa: E402
from equitylab import tech as T  # noqa: E402
from equitylab import valuation as V  # noqa: E402

check("moving average and RSI on known inputs", T.sma([1, 2, 3, 4, 5], 3) == [None, None, 2.0, 3.0, 4.0]
      and T.rsi([float(x) for x in range(1, 40)])[-1] == 100.0 and T.rsi([float(x) for x in range(40, 1, -1)])[-1] == 0.0)
line = [100.0 * 1.01 ** i for i in range(300)]
check("beta of a series against itself is 1", abs(T.rbeta(line[:150] + line[:150][::-1], line[:150] + line[:150][::-1])[-1] - 1) < 1e-9)
n_px = cal.index(d["px"]["last"]) + 1
tk, ts = k["tech"], d["tech"]
check("technical summary equals the end of the series", all(abs(tk[a] - ts[b][n_px - 1]) < 0.01 * max(1, abs(tk[a])) for a, b in
                                                             (("ma25", "ma25"), ("ma200", "ma200"), ("rsi", "rsi"), ("macd", "macd"), ("vol60", "vol60"), ("beta", "beta"))), tk)
check("every technical and valuation series is as long as the calendar", all(len(v) == len(cal) for v in list(ts.values()) + list(d["val"].values())))

# valuation: a figure takes effect on its disclosure date, holds, and lapses
st = V.step(["2024-01-04", "2024-01-05", "2024-01-08", "2026-06-01"], 4, [("2024-01-05", 10.0)])
check("a disclosed figure starts on its date and lapses when stale", st == [None, 10.0, 10.0, None], st)
v = d["val"]
check("valuation history ends on today's multiples", abs(v["pe_f"][n_px - 1] - k["per"]) < 0.02 and abs(v["pb"][n_px - 1] - k["pbr"]) < 0.01 and abs(v["dy"][n_px - 1] - k["dy"]) < 2e-4,
      (v["pe_f"][n_px - 1], k["per"], v["pb"][n_px - 1], k["pbr"], v["dy"][n_px - 1], k["dy"]))
j = cal.index("2021-09-29")
check("P/B is continuous across a split", v["pb"][j - 1] and v["pb"][j] and abs(v["pb"][j] / v["pb"][j - 1] - 1) < 0.1, (v["pb"][j - 1], v["pb"][j]))

# screener: a row agrees with the page of that stock
tab = screen.table()
rows = {r[0]: dict(zip(tab["keys"], r)) for r in tab["rows"]}
check("screener covers the market", len(rows) > 3500 and tab["counts"]["with_financials"] > 3000, tab["counts"])
for code_ in ("7203", "4586", "6758"):
    r, kk = rows[code_], stock.detail(code_)["kpi"]
    pairs = [(r["close"], kk["close"]), (r["mcap"], kk["mcap"]), (r["per"], kk["per"]), (r["pbr"], kk["pbr"]), (r["dy"], kk["dy"]), (r["roe"], kk["roe"]),
             (r["r1m"], kk["ret"]["1M"]["stock"]), (r["r1y"], kk["ret"]["1Y"]["stock"]), (r["ytd"], kk["ret"]["YTD"]["stock"]), (r["adv"], kk["adv"]),
             (r["rsi"], kk["tech"]["rsi"]), (r["ma200"], kk["tech"]["ma200_dev"]), (r["beta"], kk["tech"]["beta"]), (r["short"] or 0, kk["short_total"] or 0),
             (r["mlr"], kk["margin"]["ratio"] if kk["margin"] else None)]
    bad = [p_ for p_ in pairs if not (p_[0] == p_[1] or (p_[0] is not None and p_[1] is not None and abs(p_[0] - p_[1]) <= 0.006 * max(1.0, abs(p_[1]))))]
    check(f"screener row agrees with the stock page ({code_})", not bad, bad)

# fundamentals from the annual reports, guidance track record, reactions to earnings
d_ = stock.detail("7974")
sy_ = d_["ar"]["stm"]["years"]
y_ = sy_[-1] if sy_ else {}
check("statements: years, margins and the balance sheet (7974)", len(sy_) >= 4 and y_.get("gross") is not None and abs(y_["gross_m"] - y_["gross"] / y_["sales"]) < 1e-3
      and y_["debt"] == 0 and y_["net_cash"] == y_["cash"] and y_["assets"] > y_["equity"] > 0, {k_: y_.get(k_) for k_ in ("fy", "sales", "gross", "cash", "debt", "assets", "equity")})
check("statements: ROE is net margin x turnover x leverage (7974)", y_.get("roe") is not None and abs(y_["roe"] - y_["net_m"] * y_["turnover"] * y_["leverage"]) < 2e-3, y_.get("roe"))
check("statements: free cash flow and returns (7974)", y_.get("fcf") == y_["cfo"] - y_["capex"] and y_["returned"] == (y_["div_paid"] or 0) + (y_["buyback"] or 0))
d_ = stock.detail("7203")
sh_ = d_["ar"]["seg_hist"]
check("segments by year (7203)", len(sh_["years"]) >= 4 and len(sh_["rows"]) >= 2 and all(len(r_["sales"]) == len(sh_["years"]) for r_ in sh_["rows"]), sh_["years"])
tr_ = d_["fin"]["track"]
check("guidance track record (7203)", len(tr_) >= 4 and all(t_["up"] + t_["down"] == t_["n"] for t_ in tr_) and any(t_["op_act"] is not None for t_ in tr_), tr_[-1] if tr_ else None)
rx_ = d_["fin"]["reactions"]
ci_ = {x_: i_ for i_, x_ in enumerate(d_["cal"])}
r_ = rx_[-1] if rx_ else None
ok_ = False
if r_:
    j_ = ci_[r_["day"]]
    ok_ = abs(d_["px"]["c"][j_] / d_["px"]["c"][j_ - 1] - 1 - r_["r1"]) < 1e-3 and (r_["day"] > r_["disc"]) == r_["after"]
check("reaction to earnings is the next session's move (7203)", len(rx_) >= 8 and ok_, r_)
check("financial company: no debt or free cash flow measures (8306)", all(y["debt"] is None and y["fcf"] is None for y in stock.detail("8306")["ar"]["stm"]["years"]))
check("ETF has an empty statements block (1306)", not (stock.detail("1306")["ar"].get("stm") or {}).get("years"))

# market dashboard
from equitylab import market  # noqa: E402
m_ = market.overview()
ix_ = {i_["code"]: i_ for i_ in m_["indices"]}
from equitylab import charts as charts_
b_ = charts_.bars(["6758", "7203", "9999"], 250)
d_ = stock.detail("6758")
i_ = d_["cal"].index(b_["dates"][0])
check("chart wall: bars agree with the stock page", b_["missing"] == ["9999"] and len(b_["dates"]) - b_["lead"] == 250
      and all(abs((d_["px"]["c"][i_ + k] or 0) - (b_["rows"]["6758"][3][k] or 0)) < 0.01 for k in range(len(b_["dates"]))), b_["lead"])
w_ = charts_.bars(["6758"], 1260)
check("chart wall: weekly bars", w_["weekly"] and w_["rows"]["6758"][3][-1] == b_["rows"]["6758"][3][-1] and 250 < len(w_["dates"]) - w_["lead"] < 280, len(w_["dates"]))
check("market: indices, sectors, flows", len(m_["indices"]) >= 10 and len(m_["sectors"]) == 33 and ix_["0000"]["last"] == stock._tpx()[m_["asof"]]
      and len(m_["flows"]["series"]) == 6 and 0.2 < m_["short"]["ratio"][-1] < 0.6, (len(m_["indices"]), len(m_["sectors"])))
t = screen.table()
b_ = t["breadth"]
kx_ = {n_: i_ for i_, n_ in enumerate(t["keys"])}
se_ = {u_["code"]: u_["sector"] for u_ in stock.universe()}
co_ = [r_ for r_ in t["rows"] if se_.get(r_[0]) not in ("Not in TSE-33", "", None)]
up_ = sum(1 for r_ in co_ if r_[kx_["va"]] is not None and (r_[kx_["chg"]] or 0) > 0)
check("market: breadth agrees with the screener rows", b_["dates"][-1] == t["asof"] and abs(b_["up"][-1] - up_) <= 3 and b_["up"][-1] + b_["down"][-1] + b_["flat"][-1] <= b_["n"], (b_["up"][-1], up_))
acc_ = {}
for r_ in co_:
    if r_[kx_["mcap"]] and r_[kx_["chg"]] is not None:
        a_ = acc_.setdefault(se_[r_[0]], [0.0, 0.0])
        a_[0] += r_[kx_["mcap"]] * r_[kx_["chg"]]
        a_[1] += r_[kx_["mcap"]]
off_ = [s_["name"] for s_ in m_["sectors"] if abs(acc_[s_["name"]][0] / acc_[s_["name"]][1] - s_["r1d"]) > 0.012]
check("market: each sector index moves with its constituents", not off_, off_)

from equitylab import day as day_  # noqa: E402
f_ = day_.facts()
tp_ = next(x for x in f_["indices"] if x["code"] == "0000")
bq_ = f_["breadth"]
check("day page: TOPIX, breadth and contributions hang together", f_["date"] == m_["asof"] and abs(tp_["chg"] - ix_["0000"]["r1d"]) < 1e-4
      and bq_["up"] + bq_["down"] + bq_["flat"] == bq_["n"] and len(f_["sectors"]) == 33 and abs(f_["contrib"]["approx"] - tp_["chg"]) < 0.004
      and len(f_["movers"]["up"]) == 10 and "SUMMARY" in f_["brief"] and len(f_["summary"]) >= 5, (tp_["chg"], f_["contrib"]["approx"]))
p_ = day_.facts(f_["dates"][-5], "t100")
check("day page: an earlier day and another universe", p_["date"] == f_["dates"][-5] and p_["movers"]["n"] <= 100 and p_["movers"]["universe"] == "TOPIX 100", p_["movers"]["n"])

from equitylab import events as ev_  # noqa: E402
c_ = ev_.calendar("2027-01-01", "2027-12-31")
sq_ = [x["date"][5:] for x in c_["events"] if x["cat"] == "deriv" and x["region"] == "JP" and x["title"].endswith("SQ")]
check("calendar: 2027 SQ days and TSE holidays are those JPX publishes",
      sq_ == "01-08 02-12 03-12 04-09 05-14 06-11 07-09 08-13 09-10 10-08 11-12 12-10".split()
      and [d[5:] for d in sorted(c_["closed"])] == "01-01 01-11 02-11 02-23 03-22 04-29 05-03 05-04 05-05 07-19 08-11 09-20 09-23 10-11 11-03 11-23 12-31".split(), sq_)
t_ = {x["title"]: x["date"] for x in c_["events"] if x["date"] < "2027-02-01"}
check("calendar: rule, published and data rows together, in date order", t_.get("BOJ policy decision and Outlook Report") == "2027-01-22" and t_.get("TOPIX free-float review: trade at the close") == "2027-01-28"
      and t_.get("Last day with rights (Jan)") == "2027-01-27" and [x["date"] for x in c_["events"]] == sorted(x["date"] for x in c_["events"])
      and not any("constituent review" in x["title"] for x in c_["events"]) and all(x["url"] for x in c_["events"] if x["src"] == "file"), t_)

# BloombergDB alone (the office): the same page and table without the archive, in a separate process
import subprocess  # noqa: E402
from equitylab import bbg  # noqa: E402
if bbg.available():
    probe = ("import json; from equitylab import stock, screen, market, charts, factors, day; d = stock.detail('7203'); t = screen.build(); k = d['kpi'];"
             "f = factors.table('t500'); fk = f['keys'].index('value'); v = f['factors'][0]; an = d['fin']['analyst']; dy = day.facts();"
             "fa = dict(n=f['n'], nf=len(f['factors']), ls=v['ls']['m1'], q=v['q']['m1'], hist=len(f['hist']['m1']['rows']), rows=len(f['rows']),"
             "rng=[min(r[fk] for r in f['rows'] if r[fk] is not None), max(r[fk] for r in f['rows'] if r[fk] is not None)], path=f['path']['value'][-1], m3=v['ls']['m3'],"
             "an=[len(an['dates']), an['next_earn']['date'] > an['last_earn']['date'], len(an['surprises'])], day=[len(dy['factors'] or []), dy['earnings'] is not None, 'FACTORS' in dy['brief']]);"
             "m = market.overview(); b = charts.bars(['NKY Index', '0000'], 250, 'index'); s = charts.bars(['7203'], 120);"
             "i = d['cal'].index(s['dates'][0]);"
             "mk = dict(ix=[x['code'] for x in m['indices']], nsec=len(m['sectors']), basis=m['sector_basis'], world=len(m['world']), tpx=m['series']['0000']['c'][-1],"
             "nky=b['rows'].get('NKY Index', [[], [], [], [None]])[3][-1], btpx=b['rows']['0000'][3][-1],"
             "same=all(abs((d['px']['c'][i + j] or 0) - (s['rows']['7203'][3][j] or 0)) < 0.01 for j in range(len(s['dates']))));"
             "r = dict(zip(t['keys'], next(x for x in t['rows'] if x[0] == '7203')));"
             "print(json.dumps(dict(mode=stock.status()['mode'], src=d['px']['src'], n=len(d['cal']), per=k['per'], pbr=k['pbr'], mcap=k['mcap'], sector=d['meta']['sector'],"
             "rows=len(t['rows']), rper=r['per'], rpbr=r['pbr'], rmcap=r['mcap'], q=len(d['fin']['quarterly']), mk=mk, fa=fa)))")
    env = dict(os.environ, EQUITYLAB_SOURCE="bbg", EQUITYLAB_DATA=os.path.join(os.environ.get("TEMP", "."), "equitylab_smoke_bbg"), PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-c", probe], cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))), env=env, capture_output=True, text=True)
    try:
        import json
        o = json.loads(out.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        o = {}
    check("runs on BloombergDB alone", o.get("mode") == "bbg" and o.get("src") == "BloombergDB" and o.get("n", 0) > 200 and o.get("rows", 0) > 1000, out.stderr[-400:] or o)
    check("BloombergDB mode: sector, valuation and screener agree", bool(o) and o["sector"] == "Transportation Equipment" and o["per"] and o["per"] == o["rper"]
          and o["pbr"] == o["rpbr"] and o["mcap"] == o["rmcap"] and o["q"] >= 8, o)
    mk = o.get("mk") or {}
    check("BloombergDB mode: market page from Bloomberg series (TOPIX, Nikkei 225, 33 sector indices)", "0000" in mk.get("ix", []) and "NKY Index" in mk.get("ix", [])
          and mk.get("nsec") == 33 and mk.get("basis") == "TOPIX sector indices" and mk.get("world", 0) >= 5, mk)
    check("BloombergDB mode: chart wall agrees with the stock page and the index series", bool(mk) and mk["same"] and mk["nky"] and mk["btpx"] == mk["tpx"], mk)
    fa = o.get("fa") or {}
    check("BloombergDB mode: factors (scores rank 0–1, best less worst fifth agrees with the fifths and with the path)", bool(fa) and 400 < fa["n"] <= 500 and fa["nf"] == 7
          and fa["hist"] == fa["rows"] == fa["n"] and fa["rng"][0] > 0 and fa["rng"][1] == 1 and abs(fa["ls"] - (fa["q"][4] - fa["q"][0])) < 2e-5 and abs(fa["path"] - fa["m3"]) < 1e-9, fa)
    check("BloombergDB mode: analysts on the stock page, factors and earnings on the Day page", bool(fa) and fa["an"][0] > 20 and fa["an"][1] and fa["an"][2] >= 4 and fa["day"] == [7, True, True], fa)
else:
    print("skip BloombergDB mode (module not importable: " + str(bbg.error()) + ")")

print("\n" + ("ALL OK" if not fails else f"{len(fails)} FAILED: " + ", ".join(fails)))
sys.exit(1 if fails else 0)
