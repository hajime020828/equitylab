"""Basket library checks against a throw-away database: python tests\\store_test.py"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8")
tmp = tempfile.mkdtemp(prefix="equitylab_store_")
os.environ["EQUITYLAB_BASKET_STORE"] = os.path.join(tmp, "t.db")
from equitylab.basket import store
# create → unchanged save adds no version → changed save adds one
r = store.save("Alpha", "weight", [["7203", "60"], ["6758", "40"], ["", ""]], notional=1000, note="first")
assert r["created"] and r["version"] == 1 and r["n"] == 2
assert not store.save("Alpha", "weight", [["7203", 60], ["6758", 40.0]], notional=1000)["changed"]
r = store.save("Alpha", "shares", [["7203", "1,000"], ["6758", "-500"], ["8306", ""]])
assert r["changed"] and r["version"] == 2
g = store.get("Alpha")
assert g["unit"] == "shares" and g["positions"] == [["7203", "1000"], ["6758", "-500"], ["8306", ""]] and g["note"] == "first"
assert store.get("Alpha", 1)["positions"] == [["7203", "60"], ["6758", "40"]] and store.get("Alpha", 1)["notional"] == 1000
assert [h["version"] for h in store.history("Alpha")] == [2, 1]

# weights date: part of the content (a new date is a new version), kept by duplicate and revert, dropped for a share count, checked
r = store.save("Dated", "weight", [["7203", 60], ["6758", -40]], notional=500, asof="2026-03-02")
assert r["version"] == 1 and store.get("Dated")["asof"] == "2026-03-02"
assert not store.save("Dated", "weight", [["7203", 60], ["6758", -40]], notional=500, asof="2026-03-02")["changed"]
assert store.save("Dated", "weight", [["7203", 60], ["6758", -40]], notional=500, asof="2026-04-01")["version"] == 2
assert store.save("Dated", "weight", [["7203", 60], ["6758", -40]], notional=500)["version"] == 3 and store.get("Dated")["asof"] is None
assert store.revert("Dated", 1)["version"] == 4 and store.get("Dated")["asof"] == "2026-03-02"
assert [h["asof"] for h in store.history("Dated")] == ["2026-03-02", None, "2026-04-01", "2026-03-02"]
store.duplicate("Dated", "Dated copy"); assert store.get("Dated copy")["asof"] == "2026-03-02"
assert next(b for b in store.list_baskets() if b["name"] == "Dated")["asof"] == "2026-03-02"
store.save("Dated sh", "shares", [["7203", 100]], asof="2026-03-02"); assert store.get("Dated sh")["asof"] is None
try:
    store.save("Dated", "weight", [["7203", 1]], asof="3/2/2026"); raise AssertionError("bad date accepted")
except ValueError:
    pass
for nm in ("Dated", "Dated copy", "Dated sh"):
    store.purge(store.delete(nm)["id"])

# list, note, rename (a clash is refused), duplicate
store.set_note("Alpha", "core idea")
store.save("Beta", "jpy", [["9984", "250.5"]])
ls = store.list_baskets()
assert {b["name"] for b in ls} == {"Alpha", "Beta"} and next(b for b in ls if b["name"] == "Alpha")["versions"] == 2
try:
    store.rename("Beta", "Alpha"); raise AssertionError("duplicate name must be refused")
except ValueError:
    pass
store.rename("Beta", "Beta 2")
assert store.duplicate("Alpha", "Alpha copy")["created"] and store.get("Alpha copy")["positions"] == g["positions"]
for bad in ("", "bbg/x", "a/b", "x" * 61):
    try:
        store.save(bad, "weight", [["7203", 1]]); raise AssertionError(f"bad name accepted: {bad!r}")
    except ValueError:
        pass
try:
    store.save("Empty", "weight", []); raise AssertionError("empty basket must be refused")
except ValueError:
    pass

# revert = old content saved as a new version; nothing erased
r = store.revert("Alpha", 1)
assert r["version"] == 3 and store.get("Alpha")["unit"] == "weight" and len(store.history("Alpha")) == 3

# delete → trash → name is free → restore gets a fresh name if taken → purge
t = store.delete("Alpha")
assert "Alpha" not in {b["name"] for b in store.list_baskets()} and [b["name"] for b in store.list_baskets(trash=True)] == ["Alpha"]
try:
    store.get("Alpha"); raise AssertionError("deleted basket must not open")
except FileNotFoundError:
    pass
store.save("Alpha", "weight", [["4063", 1]])                      # reuse the name while the old one is in the trash
back = store.restore(t["id"])
assert back["name"] == "Alpha (2)" and len(store.history("Alpha (2)")) == 3
t2 = store.delete("Alpha (2)")
store.purge(t2["id"])
assert store.list_baskets(trash=True) == []
try:
    store.purge(t2["id"]); raise AssertionError("purging twice must fail")
except FileNotFoundError:
    pass

# CSV in / out and the one-time folder import
d = os.path.join(tmp, "csvs"); os.makedirs(d)
with open(os.path.join(d, "Gamma.csv"), "w", encoding="utf-8-sig", newline="") as f:
    f.write("code,shares,name\r\n7203,100,x\r\n6758,-200,y\r\n")
assert store.import_dir(d) == ["Gamma"] and store.get("Gamma")["unit"] == "shares"
store.delete("Gamma")
assert store.import_dir(d) == []                                  # imported once: a deleted basket does not come back
assert store.to_csv("Beta 2").splitlines()[:2] == ["code,notional", "9984,250.5"]
dump = store.dump()
json.dumps(dump)
assert {b["name"] for b in dump["baskets"]} >= {"Alpha", "Beta 2", "Alpha copy", "Gamma"}
print("store:", [(b["name"], b["n"], b["unit"], f"v{b['version']}") for b in store.list_baskets()], "trash", [b["name"] for b in store.list_baskets(trash=True)])
print("OK")
