r"""Create the report PDF for a saved basket from the command line (the EquityLab server must be running).

    python tools\make_report.py core10
    python tools\make_report.py LS_sample --bench syn:t100 --period 126 --out C:\tmp\ls.pdf
    python tools\make_report.py bbg/core10 --notional 3000        # notional for a weight-based basket (¥mn)

--bench takes the benchmark ID used on screen (TPX Index / NKY Index / syn:core30 / seg:Growth / sec:Banks / basket:<name>, etc.).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request


def call(url: str, body: dict | None = None, timeout: int = 180) -> bytes:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8") if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def main():
    ap = argparse.ArgumentParser(description="EquityLab report PDF")
    ap.add_argument("basket", help="basket name (baskets\\<name>.csv; for baskets on the BloombergDB side use bbg/<name>)")
    ap.add_argument("--bench", default="TPX Index")
    ap.add_argument("--period", type=int, default=252, help="analysis period (business days; 0 = all)")
    ap.add_argument("--part", type=float, default=0.10, help="participation (fraction of ADV)")
    ap.add_argument("--notional", type=float, default=1000, help="notional for weight-based baskets (JPY mn)")
    ap.add_argument("--url", default="http://127.0.0.1:8790")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    bk = json.loads(call(f"{a.url}/api/basket?id={urllib.parse.quote(a.basket)}"))
    k = 1e6 if bk["unit"] == "jpy" else 1

    def num(v):
        try:
            return float(str(v).replace(",", "")) * k
        except ValueError:
            return None

    req = dict(positions=[[c, num(v)] for c, v in bk["positions"]], unit=bk["unit"], notional=a.notional * 1e6,
               bench=a.bench, period=a.period, part=a.part)
    pdf = call(f"{a.url}/api/report/pdf", dict(name=bk["name"], req=req))
    if not pdf.startswith(b"%PDF"):
        raise SystemExit("Could not create the PDF: " + pdf[:300].decode("utf-8", "replace"))
    out = a.out or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "out", f"{bk['name']}_report.pdf")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "wb") as f:
        f.write(pdf)
    print(f"{out}  ({len(pdf) / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
