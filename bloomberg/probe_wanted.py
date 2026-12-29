r"""Check on a Bloomberg terminal which of the series and fields in wanted.json really exist.

    python bloomberg\probe_wanted.py            → prints a table and writes bloomberg\probe_result.json

Reads only (reference and history requests for a handful of securities); writes nothing to BloombergDB. Needs blpapi
and a logged-in terminal on localhost:8194. A field that returns a value is not thereby correct: look at the sample
values in the result before adding it to BloombergDB (see do_not_use in wanted.json for fields known to be wrong).
"""
from __future__ import annotations

import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = ["7203 JT Equity", "6758 JT Equity", "8306 JT Equity", "9984 JT Equity", "4063 JT Equity"]   # a bank included: its statements differ


def _session():
    import blpapi
    o = blpapi.SessionOptions()
    o.setServerHost("localhost")
    o.setServerPort(8194)
    s = blpapi.Session(o)
    if not s.start() or not s.openService("//blp/refdata"):
        return None
    return s


def _collect(session, req):
    import blpapi
    session.sendRequest(req)
    out = []
    while True:
        ev = session.nextEvent(30000)
        for msg in ev:
            out.append(msg)
        if ev.eventType() in (blpapi.Event.RESPONSE, blpapi.Event.TIMEOUT):
            return out


def reference(session, securities, fields, overrides=None) -> dict:
    """security → field → value, or "<INVALID …>" / "<SECURITY ERROR>" / None when empty."""
    req = session.getService("//blp/refdata").createRequest("ReferenceDataRequest")
    for x in securities:
        req.getElement("securities").appendValue(x)
    for f in fields:
        req.getElement("fields").appendValue(f)
    for k, v in (overrides or {}).items():
        ov = req.getElement("overrides").appendElement()
        ov.setElement("fieldId", k)
        ov.setElement("value", v)
    out = {}
    for msg in _collect(session, req):
        if not msg.hasElement("securityData"):
            continue
        arr = msg.getElement("securityData")
        for j in range(arr.numValues()):
            sd = arr.getValueAsElement(j)
            rec = out.setdefault(sd.getElementAsString("security"), {})
            if sd.hasElement("securityError"):
                rec.update({f: "<SECURITY ERROR>" for f in fields})
                continue
            bad = {}
            if sd.hasElement("fieldExceptions"):
                fe = sd.getElement("fieldExceptions")
                for k in range(fe.numValues()):
                    e = fe.getValueAsElement(k)
                    bad[e.getElementAsString("fieldId")] = e.getElement("errorInfo").getElementAsString("category")
            fd = sd.getElement("fieldData")
            for f in fields:
                if f in bad:
                    rec[f] = f"<INVALID {bad[f]}>"
                elif fd.hasElement(f):
                    try:
                        rec[f] = fd.getElement(f).getValueAsString()
                    except Exception:  # noqa: BLE001  a bulk field
                        rec[f] = "<BULK>"
                else:
                    rec[f] = None
    return out


def history(session, security, field, days=20, periodicity="DAILY") -> list:
    """[(date, value)] of the last `days` calendar days, or the error as a string."""
    end = datetime.date.today()
    req = session.getService("//blp/refdata").createRequest("HistoricalDataRequest")
    req.getElement("securities").appendValue(security)
    req.getElement("fields").appendValue(field)
    req.set("startDate", (end - datetime.timedelta(days=days)).strftime("%Y%m%d"))
    req.set("endDate", end.strftime("%Y%m%d"))
    req.set("periodicitySelection", periodicity)
    rows = []
    for msg in _collect(session, req):
        if not msg.hasElement("securityData"):
            continue
        sd = msg.getElement("securityData")
        if sd.hasElement("securityError"):
            return "<SECURITY ERROR>"
        if sd.hasElement("fieldExceptions") and sd.getElement("fieldExceptions").numValues():
            return "<INVALID FIELD>"
        fd = sd.getElement("fieldData")
        for k in range(fd.numValues()):
            e = fd.getValueAsElement(k)
            if e.hasElement(field):
                rows.append((str(e.getElementAsDatetime("date"))[:10], e.getElementAsFloat(field)))
    return rows


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    want = json.load(open(os.path.join(HERE, "wanted.json"), encoding="utf-8"))
    try:
        s = _session()
    except ImportError:
        print("blpapi is not installed here: run this on the machine with the Bloomberg terminal.")
        return 2
    if s is None:
        print("No Bloomberg terminal on localhost:8194 (log in to the terminal first).")
        return 2
    result = dict(run=datetime.datetime.now().isoformat(timespec="seconds"), series=[], fields=[])
    print("SERIES (PX_LAST, last 20 days)")
    for x in want["series"]:
        h = history(s, x["ticker"], "PX_LAST")
        ok = isinstance(h, list) and len(h) >= 5
        name = (reference(s, [x["ticker"]], ["NAME"]).get(x["ticker"]) or {}).get("NAME") if ok else None
        row = dict(ticker=x["ticker"], wanted_as=x["name"], ok=ok, bloomberg_name=name, n=len(h) if isinstance(h, list) else 0,
                   last=h[-1] if ok else None, error=None if isinstance(h, list) else h)
        result["series"].append(row)
        print(f"  {'OK  ' if ok else 'NO  '} {x['ticker']:16s} wanted as {x['name']:28s} Bloomberg: {name or row['error'] or 'no data'}  {row['last'] or ''}")
    print("\nFIELDS (five companies: Toyota, Sony, MUFG, SoftBank Group, Shin-Etsu)")
    for x in want["fields"]:
        f, kind = x["field"], x["kind"]
        if kind == "estimate":                                   # as BloombergDB asks: blended forward year
            got = reference(s, SAMPLE, [f], {"BEST_FPERIOD_OVERRIDE": "1BF"})
            hist = history(s, SAMPLE[0], f, days=60, periodicity="WEEKLY")
        elif kind == "fundamental":
            got = reference(s, SAMPLE, [f])
            hist = history(s, SAMPLE[0], f, days=800, periodicity="QUARTERLY")
        else:
            got, hist = reference(s, SAMPLE, [f]), None
        vals = {t: (got.get(t) or {}).get(f) for t in SAMPLE}
        n_ok = sum(1 for v in vals.values() if v is not None and not str(v).startswith("<"))
        invalid = any(str(v).startswith("<INVALID") for v in vals.values())
        hist_ok = None if hist is None else (isinstance(hist, list) and len(hist) >= 2)
        ok = n_ok >= 3 and not invalid and hist_ok is not False
        result["fields"].append(dict(field=f, kind=kind, ok=ok, values=vals, history=hist if isinstance(hist, list) else None, history_error=None if hist is None or isinstance(hist, list) else hist))
        print(f"  {'OK  ' if ok else 'NO  '} {f:32s} {kind:11s} values {n_ok}/5  history {'-' if hist is None else len(hist) if isinstance(hist, list) else hist}  e.g. {vals[SAMPLE[0]]}")
    out = os.path.join(HERE, "probe_result.json")
    json.dump(result, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    n1, n2 = sum(r["ok"] for r in result["series"]), sum(r["ok"] for r in result["fields"])
    print(f"\n{n1}/{len(result['series'])} series and {n2}/{len(result['fields'])} fields answered. Written to {out}")
    print("Check that each Bloomberg name is the index meant, and that the sample values are plausible, before adding anything.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
