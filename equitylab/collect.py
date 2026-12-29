"""Collect public supply-and-demand data into data\\collected.db. Personal, low-frequency use: one request at a time,
config.DELAY seconds apart, and every downloaded file is kept unmodified under data\\raw\\.

    python -m equitylab.collect daily            # everything below, once a day after 17:30 JST
    python -m equitylab.collect jsf              # Japan Securities Finance: balances, lending fee, restrictions (3 CSV files)
    python -m equitylab.collect short            # JPX short positions (0.5%+): files newer than the last one held
    python -m equitylab.collect short --since 2026-01-01      # backfill (JPX keeps the current month and the 12 before it)
    python -m equitylab.collect margin           # JPX margin balances by issue (daily PDF; JPX keeps 5 business days)
    python -m equitylab.collect flags            # JPX daily-publication names and margin regulations (HTML)
    python -m equitylab.collect status           # what is held

Sources do not keep history (JSF: latest day only; margin PDF: 5 days; short positions: 13 months), so a day
that is not collected is lost. Needs xlrd (short positions) and PyMuPDF or pdfplumber (margin PDF).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import os
import re
import sys
import time
import urllib.error
import urllib.request

from . import config
from . import collected as store
JPX = "https://www.jpx.co.jp"
JSF = "https://www.taisyaku.jp/data/"
_last_req = [0.0]


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────────────
def fetch(url: str, source: str, name: str) -> bytes:
    """GET with the configured delay; the bytes are also written to data\\raw\\<source>\\<name>."""
    wait = config.DELAY - (time.time() - _last_req[0])
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": config.UA, "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            body = r.read()
    finally:
        _last_req[0] = time.time()
    d = os.path.join(config.RAW, source)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), "wb") as f:
        f.write(body)
    return body


def _num(s) -> float | None:
    """'1,400' -> 1400.0, '▲ 2,300' -> -2300.0, '0.8%' -> 0.8, '*' / '-' / '' / '*****' -> None."""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    t = str(s).strip().replace(",", "").replace("%", "").replace(" ", "").replace("　", "")
    neg = t.startswith(("▲", "△", "-")) and len(t) > 1
    t = t.lstrip("▲△-")
    if not t or not re.fullmatch(r"\d+(\.\d+)?", t):
        return None
    return -float(t) if neg else float(t)


def _iso(s) -> str | None:
    """'2026/12/03', '20261203', '2026-12-3' -> '2026-12-03'."""
    m = re.match(r"\s*(\d{4})[/\-.]?(\d{1,2})[/\-.]?(\d{1,2})", str(s or ""))
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


def _code(v) -> str | None:
    """7203.0 / '72030' / '285A' / '285A0' -> 4-character code."""
    if isinstance(v, float) and v == int(v):
        v = int(v)
    t = str(v).strip().upper()
    if re.fullmatch(r"\d{3}[0-9A-Z]0", t):
        t = t[:4]
    return t if re.fullmatch(r"\d{3}[0-9A-Z]", t) else None


# ── Japan Securities Finance ─────────────────────────────────────────────────────────────────────────
def parse_jsf_balance(raw: bytes) -> list[dict]:
    rows = list(csv.reader(io.StringIO(raw.decode("cp932", "replace"))))
    h = {name: i for i, name in enumerate(rows[0])}
    need = ["申込日", "銘柄コード", "取引所区分名", "速報／確報", "融資新規株数", "融資返済株数", "融資残高株数",
            "貸株新規株数", "貸株返済株数", "貸株残高株数", "差引残高株数"]
    miss = [n for n in need if n not in h]
    if miss:
        raise ValueError(f"zandaka.csv: columns missing {miss}")
    out = []
    for r in rows[1:]:
        if len(r) <= h["差引残高株数"] or not r[h["取引所区分名"]].startswith("東証"):
            continue
        code, d = _code(r[h["銘柄コード"]]), _iso(r[h["申込日"]])
        if not code or not d:
            continue
        out.append(dict(date=d, code=code, status="final" if "確報" in r[h["速報／確報"]] else "prelim",
                        loan_new=_num(r[h["融資新規株数"]]), loan_ret=_num(r[h["融資返済株数"]]), loan_out=_num(r[h["融資残高株数"]]),
                        stock_new=_num(r[h["貸株新規株数"]]), stock_ret=_num(r[h["貸株返済株数"]]), stock_out=_num(r[h["貸株残高株数"]]),
                        net=_num(r[h["差引残高株数"]])))
    return out


def parse_jsf_fee(raw: bytes) -> list[dict]:
    rows = list(csv.reader(io.StringIO(raw.decode("cp932", "replace"))))
    hi = next(i for i, r in enumerate(rows) if r and r[0].strip() == "貸借申込日")
    h = {name.strip(): i for i, name in enumerate(rows[hi])}
    out = []
    for r in rows[hi + 1:]:
        if len(r) < len(h) or not r[h["取引所区分"]].startswith("東証"):
            continue
        code, d = _code(r[h["コード"]]), _iso(r[h["貸借申込日"]])
        if not code or not d:
            continue
        out.append(dict(date=d, code=code, settle_date=_iso(r[h["決済日"]]), excess=_num(r[h["貸株超過株数"]]),
                        max_rate=_num(r[h["最高料率（円）"]]), rate=_num(r[h["当日品貸料率（円）"]]), days=_num(r[h["当日品貸日数"]]),
                        prev_rate=_num(r[h["前日品貸料率（円）"]]), note=r[h["備考"]].strip(), restriction=r[h["制限"]].strip()))
    return out


_JSF_ACTION = {"注意喚起": "Caution", "申込制限": "Applications restricted", "申込停止": "Applications suspended"}


def parse_jsf_restrict(raw: bytes, snap: str) -> list[dict]:
    rows = list(csv.reader(io.StringIO(raw.decode("cp932", "replace"))))
    hi = next(i for i, r in enumerate(rows) if len(r) > 1 and r[1].strip() == "銘柄コード")
    out = {}
    for r in rows[hi + 1:]:
        if len(r) < 6:
            continue
        code = _code(r[1])
        if not code:
            continue
        act = _JSF_ACTION.get(r[3].strip(), r[3].strip())
        row = dict(snap_date=snap, kind="jsf_restrict", code=code, since=_iso(r[5]) or "",
                   detail=f"{act}: {r[4].strip()}" if r[4].strip() else act, basis="new" if r[0].strip() else "")
        out[(code, row["since"], row["detail"])] = row
    return list(out.values())


def run_jsf() -> None:
    today = dt.date.today().isoformat()
    for fname, table, parse in (("zandaka.csv", "jsf_balance", parse_jsf_balance), ("shina.csv", "jsf_fee", parse_jsf_fee),
                                ("seigenichiran.csv", "flag", None)):
        url = JSF + fname
        try:
            raw = fetch(url, "jsf", f"{today}_{time.strftime('%H%M')}_{fname}")
            rows = parse_jsf_restrict(raw, today) if parse is None else parse(raw)
            if table == "jsf_balance" and rows:
                # the same URL is first the preliminary and later the final figure: never replace final with preliminary
                d = rows[0]["date"]
                final = {r["code"] for r in store.q("SELECT code FROM jsf_balance WHERE date=? AND status='final'", (d,))}
                rows = [r for r in rows if r["status"] == "final" or r["code"] not in final]
            n = store.upsert(table, rows)
            key = f"{rows[0].get('date', today)}:{rows[0].get('status', '')}" if rows else today
            store.log("jsf:" + fname, key, "ok", url, n, len(raw))
            print(f"  jsf {fname:20s} {n:>6,} rows  ({key})")
        except Exception as e:  # noqa: BLE001  one file failing must not stop the others
            store.log("jsf:" + fname, today, "error", url, note=f"{type(e).__name__}: {e}")
            print(f"  jsf {fname:20s} FAILED  {type(e).__name__}: {e}")


# ── JPX short positions ──────────────────────────────────────────────────────────────────────────────
def parse_short_xls(raw: bytes, disc_date: str) -> list[dict]:
    import xlrd
    wb = xlrd.open_workbook(file_contents=raw)
    sh = wb.sheet_by_index(0)
    hi = next((r for r in range(min(sh.nrows, 30)) if "Date of Calculation" in [str(v).strip() for v in sh.row_values(r)]), None)
    if hi is None:
        raise ValueError("short positions: header row not found")
    c0 = [str(v).strip() for v in sh.row_values(hi)].index("Date of Calculation")

    def date_of(v):
        if isinstance(v, float) and v > 30000:
            return xlrd.xldate_as_datetime(v, wb.datemode).date().isoformat()
        return _iso(v)

    def txt(v):
        t = str(v).strip()
        return "" if t in ("-", "N/A", "n/a", "－") else t

    out = {}
    for r in range(hi + 1, sh.nrows):
        v = sh.row_values(r)[c0:c0 + 15]
        if len(v) < 15:
            continue
        code, calc = _code(v[1]), date_of(v[0])
        if not code or not calc or not txt(v[4]):
            continue
        row = dict(disc_date=disc_date, calc_date=calc, code=code, seller=txt(v[4]), seller_addr=txt(v[5]), dic_name=txt(v[6]),
                   fund=txt(v[8]), ratio=_num(v[9]), shares=_num(v[10]), units=_num(v[11]), prev_date=date_of(v[12]),
                   prev_ratio=_num(v[13]), notes=txt(v[14]))
        out[(calc, code, row["seller"], row["fund"])] = row
    return list(out.values())


def _short_links(html: str) -> list[tuple[str, str]]:
    """[(ISO disclosure date, url)] on one month page."""
    return [(_iso(m.group(2)), JPX + m.group(1))
            for m in re.finditer(r'href="(/markets/public/short-selling/[^"]+/(\d{8})_Short_Positions\.xls)"', html)]


def run_short(since: str | None) -> None:
    if not since:
        since = (store.q("SELECT max(disc_date) FROM short_pos")[0][0] or _archive_last("eq_short_sale_report", "DiscDate")
                 or (dt.date.today() - dt.timedelta(days=14)).isoformat())
    todo: dict[str, str] = {}
    for i in range(0, 13):
        page = "index.html" if i == 0 else f"00-archives-{i:02d}.html"
        try:
            html = fetch(f"{JPX}/markets/public/short-selling/{page}", "jpx_short", page).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            print(f"  short {page}: HTTP {e.code}")
            break
        links = _short_links(html)
        todo.update({d: u for d, u in links if d > since and not store.done("jpx_short", d)})
        if not links or min(d for d, _ in links) <= since:
            break
    print(f"  short positions: {len(todo)} file(s) newer than {since}")
    for d in sorted(todo):
        url = todo[d]
        try:
            raw = fetch(url, "jpx_short", os.path.basename(url))
            rows = parse_short_xls(raw, d)
            if not rows:
                raise ValueError("no rows parsed")
            store.upsert("short_pos", rows)
            store.log("jpx_short", d, "ok", url, len(rows), len(raw))
            print(f"  short {d}  {len(rows):>5,} rows")
        except Exception as e:  # noqa: BLE001
            store.log("jpx_short", d, "error", url, note=f"{type(e).__name__}: {e}")
            print(f"  short {d}  FAILED  {type(e).__name__}: {e}")


def _archive_last(table: str, col: str) -> str | None:
    """Last date in the J-Quants archive, so the first run starts where the archive ends. None if it cannot be read."""
    try:
        import duckdb
        c = duckdb.connect(config.JQ_DB, read_only=True)
        v = c.execute(f"select max({col}) from {table}").fetchone()[0]
        c.close()
        return str(v)[:10] if v else None
    except Exception:  # noqa: BLE001
        return None


# ── JPX margin balances by issue (PDF) ───────────────────────────────────────────────────────────────
def _pdf_lines(raw: bytes) -> list[str]:
    try:
        import fitz                                          # PyMuPDF: about 1 s for 109 pages
        doc = fitz.open(stream=raw, filetype="pdf")
        text = "\n".join(p.get_text("text") for p in doc)
    except ImportError:
        import pdfplumber                                    # slower; one row per line, so split it into the same tokens
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        text = re.sub(r"(\d{3}[0-9A-Z]0) (JP[0-9A-Z]{10}) ?(株数 Shs\.|金額 Val\.)", r"\n\1\n\2 \3\n", text)
        text = re.sub(r"(?<=[\d%*\-]) (?=▲ ?[\d]|[\d*\-])", "\n", text)
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


_ISIN_SHS = re.compile(r"^(?:(\d{3}[0-9A-Z])0\s+)?JP[0-9A-Z]{10}\s*(株数 Shs\.|金額 Val\.)$")


def parse_margin_pdf(raw: bytes, date: str) -> tuple[list[dict], int]:
    """Rows and the number of rows whose parts do not add up (short != negotiable + standardized, same for long)."""
    lines = _pdf_lines(raw)
    out: dict[str, dict] = {}
    bad = 0
    for i, ln in enumerate(lines):
        m = _ISIN_SHS.match(ln)
        if not m:
            continue
        code = m.group(1) or (lines[i - 1][:4] if i and re.fullmatch(r"\d{3}[0-9A-Z]0", lines[i - 1]) else None)
        if not code:
            continue
        v = [_num(x) for x in lines[i + 1:i + 15]]
        if len(v) < 14:
            continue
        if m.group(2).startswith("株数"):
            # short, chg, ratio%, long, chg, ratio%, short negotiable, chg, short standardized, chg, long negotiable, chg, long standardized, chg
            row = dict(date=date, code=code, short=v[0], long=v[3], short_neg=v[6], short_std=v[8], long_neg=v[10], long_std=v[12],
                       short_val=None, long_val=None)
            if None in (v[0], v[3], v[6], v[8], v[10], v[12]) or abs(v[0] - v[6] - v[8]) > 0.5 or abs(v[3] - v[10] - v[12]) > 0.5:
                bad += 1
                continue
            out[code] = row
        elif code in out:
            out[code]["short_val"], out[code]["long_val"] = v[0], v[3]
    return list(out.values()), bad


def run_margin() -> None:
    page = f"{JPX}/markets/statistics-equities/margin/01.html"
    html = fetch(page, "jpx_margin", "01.html").decode("utf-8", "replace")
    links = sorted({(_iso(m.group(2)), JPX + m.group(1))
                    for m in re.finditer(r'href="(/markets/statistics-equities/margin/[^"]+/(\d{8})_mtall\.pdf)"', html)})
    todo = [(d, u) for d, u in links if not store.done("jpx_margin", d)]
    print(f"  margin balances: {len(todo)} of {len(links)} file(s) on the page not yet held")
    for d, url in todo:
        try:
            raw = fetch(url, "jpx_margin", os.path.basename(url))
            rows, bad = parse_margin_pdf(raw, d)
            if len(rows) < 2000:
                raise ValueError(f"only {len(rows)} rows parsed (expected about 4,000): layout changed?")
            store.upsert("margin", rows)
            store.log("jpx_margin", d, "ok", url, len(rows), len(raw), note=f"{bad} rows rejected" if bad else "")
            print(f"  margin {d}  {len(rows):>5,} rows" + (f"  ({bad} rejected: parts do not add up)" if bad else ""))
        except Exception as e:  # noqa: BLE001
            store.log("jpx_margin", d, "error", url, note=f"{type(e).__name__}: {e}")
            print(f"  margin {d}  FAILED  {type(e).__name__}: {e}")


# ── JPX daily-publication names and margin regulations (HTML tables) ─────────────────────────────────
def parse_first_table(html: str) -> list[list[str]]:
    """Cell texts of the first <table> on the page (the current list; the second table is the cancelled list)."""
    m = re.search(r"<table.*?</table>", html, re.S)
    if not m:
        return []
    rows = []
    for tr in re.findall(r"<tr.*?</tr>", m.group(0), re.S):
        cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if cells:
            rows.append(cells)
    return rows[1:]                                          # drop the header row


def run_flags() -> None:
    today = dt.date.today().isoformat()
    for kind, path in (("daily_pub", "/markets/equities/margin-daily/index.html"), ("margin_reg", "/markets/equities/margin-reg/index.html")):
        url = JPX + path
        try:
            html = fetch(url, "jpx_flags", f"{today}_{kind}.html").decode("utf-8", "replace")
            rows = []
            for c in parse_first_table(html):
                code = _code(c[1]) if len(c) > 2 else None
                if not code:
                    continue
                rows.append(dict(snap_date=today, kind=kind, code=code, since=_iso(c[2]) or "",
                                 detail=c[3] if len(c) > 3 else "", basis=c[4] if len(c) > 4 else ""))
            store.upsert("flag", rows)
            store.log("jpx_flags:" + kind, today, "ok", url, len(rows), len(html))
            print(f"  flags {kind:11s} {len(rows):>4} names")
        except Exception as e:  # noqa: BLE001
            store.log("jpx_flags:" + kind, today, "error", url, note=f"{type(e).__name__}: {e}")
            print(f"  flags {kind:11s} FAILED  {type(e).__name__}: {e}")


def status() -> None:
    print(f"store: {config.STORE}")
    for k, v in store.last_dates().items():
        print(f"  {k:13s} last {v['last'] or '-':10s}  {v['rows']:>9,} rows")
    err = store.q("SELECT at, source, key, note FROM fetch_log WHERE status='error' ORDER BY id DESC LIMIT 5")
    for r in err:
        print(f"  error {r['at']}  {r['source']} {r['key']}: {r['note']}")


def main() -> None:
    ap = argparse.ArgumentParser(description="EquityLab collectors")
    ap.add_argument("what", choices=["daily", "jsf", "short", "margin", "flags", "status"])
    ap.add_argument("--since", help="short positions: fetch disclosure dates after this ISO date")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    if a.what in ("daily", "jsf"):
        run_jsf()
    if a.what in ("daily", "short"):
        run_short(a.since)
    if a.what in ("daily", "margin"):
        run_margin()
    if a.what in ("daily", "flags"):
        run_flags()
    status()


if __name__ == "__main__":
    main()
