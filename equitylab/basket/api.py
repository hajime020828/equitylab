"""The basket API: what the pages under /basket/ call. The EquityLab server passes each /basket/api/… request to get() or post()."""
from __future__ import annotations

import gzip
import json
import os
import re
import threading
import time

from .. import config
from . import detail
from . import ideas
from . import engine
from . import store
BASKETS = config.BASKET_IMPORT
_NAME_RE = re.compile(r"^[\w\-ぁ-んァ-ヶー一-龠 ]{1,60}$")
_universe_gz: bytes | None = None
_report_reqs: dict[str, dict] = {}


def _find_browser() -> str | None:
    """Browser used for PDF rendering (Edge → Chrome). None if not found (printing from the screen is the fallback)."""
    cands = [config.BROWSER]
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            cands += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                      os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    return next((c for c in cands if c and os.path.isfile(c)), None)


def report_pdf(body: dict, port: int) -> bytes:
    """Render report.html to an A4 PDF with a headless browser. body = {name, req} (the same analysis request as the screen)."""
    import secrets
    import subprocess
    import tempfile
    exe = _find_browser()
    if not exe:
        raise ValueError("Edge / Chrome was not found for PDF rendering. Use Print on the report page and save as PDF")
    token = secrets.token_hex(8)
    _report_reqs[token] = body
    tmp = tempfile.mkdtemp(prefix="equitylab_pdf_")
    out = os.path.join(tmp, "report.pdf")
    try:
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--hide-scrollbars",
                        f"--user-data-dir={os.path.join(tmp, 'profile')}", "--virtual-time-budget=9000",
                        f"--print-to-pdf={out}", f"http://127.0.0.1:{port}/basket/report.html?token={token}"],
                       timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not os.path.isfile(out):
            raise ValueError("Could not create the PDF (the browser produced no output)")
        with open(out, "rb") as f:
            return f.read()
    finally:
        _report_reqs.pop(token, None)
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
_lock = threading.Lock()
_elock = threading.RLock()          # serialises engine calls so a background reload never swaps data under a running analysis


def _watch(interval: int):
    """Poll the database fingerprint; when it has changed and then stayed the same for one more poll
    (so we do not load in the middle of an ingest), reload the engine in place."""
    global _universe_gz
    import time
    pending = None
    while True:
        time.sleep(interval)
        try:
            key = engine.data_key()
            if key == engine.D.key:
                pending = None
                continue
            if key != pending:
                pending = key
                continue
            with _elock:
                d = engine.load()
                with _lock:
                    _universe_gz = None
            pending = None
            _warm()
            print(f"  data changed → reloaded: {d.N:,} names x {d.T} days, as of {d.asof} ({d.load_sec:.1f}s)", flush=True)
        except Exception as e:  # noqa: BLE001  keep serving the data already in memory
            print(f"  watch: {type(e).__name__}: {e}", flush=True)


def _bbg_dir() -> str | None:
    """BloombergDB's own baskets folder (shared with its backtest). Read-only for EquityLab."""
    try:
        p = os.path.join(os.path.dirname(engine.data_root().rstrip("\\/")), "baskets")
        return p if os.path.isdir(p) and os.path.abspath(p) != os.path.abspath(BASKETS) else None
    except Exception:
        return None


def list_baskets(trash: bool = False) -> list[dict]:
    """Library baskets (SQLite, see store.py) followed by the read-only BloombergDB ones."""
    out = store.list_baskets(trash=trash)
    d = None if trash else _bbg_dir()
    if d:
        for f in sorted(os.listdir(d)):
            if f.lower().endswith(".csv"):
                out.append(dict(id="bbg/" + f[:-4], name=f[:-4], src="bbg",
                                updated=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(os.path.join(d, f))))))
    return out


def read_basket(bid: str, version=None) -> dict:
    """{name, unit, positions[[code, quantity-as-text]], ...}. 'bbg/<name>' reads BloombergDB's CSV; anything else the library."""
    if bid.startswith("bbg/"):
        name, d = bid[4:], _bbg_dir()
        if not _NAME_RE.match(name):
            raise ValueError("bad name")
        path = os.path.join(d or "", name + ".csv")
        if not d or not os.path.isfile(path):
            raise FileNotFoundError(name)
        return store.read_csv_file(path)
    return store.get(bid, int(version) if version not in (None, "") else None)


_sum_cache: dict[str, tuple] = {}
_sum_lock = threading.Lock()        # the warm-up thread and a request must not analyse the same baskets twice


def _req_of(bk: dict) -> dict:
    """Analysis request for a stored basket with the list's fixed settings (TOPIX, one year, 10% participation)."""
    k = 1e6 if bk["unit"] == "jpy" else 1

    def num(v):
        try:
            return float(str(v).replace(",", "")) * k
        except ValueError:
            return None

    return dict(positions=[[c, num(v)] for c, v in bk["positions"]], unit=bk["unit"], asof=bk.get("asof") or "",
                notional=(float(bk.get("notional") or 0) * 1e6) or 1e9, bench="TPX Index", period=252, part=0.10)


def basket_summaries() -> dict:
    """{basket id: summary} for the basket list. Each basket is analysed once and cached until it or the data changes."""
    out = {}
    with _sum_lock:
        for b in list_baskets():
            key = (b.get("version"), b.get("updated"), engine.D.key)
            hit = _sum_cache.get(b["id"])
            if hit and hit[0] == key:
                out[b["id"]] = hit[1]
                continue
            try:
                bk = read_basket(b["id"])
                with _elock:
                    s = detail.summary(engine.analyze(_req_of(bk)))
            except Exception as e:  # noqa: BLE001  one unreadable basket must not empty the list
                s = dict(error=f"{type(e).__name__}: {e}")
            _sum_cache[b["id"]] = (key, s)
            out[b["id"]] = s
        for k_ in [k_ for k_ in _sum_cache if k_ not in out]:
            del _sum_cache[k_]
    return out


def _warm():
    """Fill the basket-list cache in the background, so the first page does not wait for every stored basket to be analysed."""
    def run():
        try:
            basket_summaries()
        except Exception as e:  # noqa: BLE001  the list computes it on demand anyway
            print(f"  warm-up: {type(e).__name__}: {e}", flush=True)
        try:
            ideas.get()                              # the Ideas tab reads past fundamentals from the database: a few seconds, once per data date
        except Exception as e:  # noqa: BLE001
            print(f"  warm-up (ideas): {type(e).__name__}: {e}", flush=True)
    threading.Thread(target=run, daemon=True).start()


CMP_MAX = 8                      # baskets drawn on top of the one being analysed


def compare(body: dict) -> dict:
    """Stored baskets over the window and against the benchmark of the request: one performance line and a few figures each.

    The line is the same one the Performance tab draws for the basket itself (return on gross, start = 100), so the lines
    of long-only and long-short baskets can be read on one axis."""
    out, dates = [], []
    for bid in [str(x) for x in (body.get("ids") or [])][:CMP_MAX]:
        try:
            bk = read_basket(bid)
            q = _req_of(bk)
            q.update({k_: body[k_] for k_ in ("bench", "bench_basket", "period", "start", "end", "at") if k_ in body})
            if q.get("asof"):                            # a basket with its own weights date keeps it
                q["at"] = ""
            with _elock:
                r = engine.analyze(q)
            if r.get("empty"):
                raise ValueError("none of its names is in the data")
            k = r["kpi"]
            dates = r["bt"]["dates"]
            out.append(dict(id=bid, name=bk["name"], p=r["bt"]["p"], n=k["n"], ls=bool(k["n_long"] and k["n_short"]), asof=r["win"].get("asof"),
                            ret=k["bt_ret"], excess=k["excess"], vol=k["bt_vol"], mdd=k["mdd"], beta=k["beta"], te=k["te"]))
        except Exception as e:  # noqa: BLE001  one unreadable basket must not hide the others
            out.append(dict(id=bid, name=bid, error=f"{type(e).__name__}: {e}"))
    return dict(dates=dates, items=out)


def save_basket(body: dict) -> dict:
    return store.save(body.get("name"), body.get("unit") or "weight", body.get("positions"), body.get("notional"), body.get("note"),
                      asof=body.get("asof"))


class Raw:
    """A reply that is not JSON: the bytes and their type."""
    def __init__(self, body: bytes, ctype: str, gz: bool = False):
        self.body, self.ctype, self.gz = body, ctype, gz


def _bench(tgt: dict | None):
    """A saved basket named as the benchmark ("basket:<id>") is read and passed along with the request."""
    bid = str((tgt or {}).get("bench") or "")
    if bid.startswith("basket:"):
        bk = read_basket(bid[7:])
        tgt["bench_basket"] = dict(id=bid, name=bk["name"], unit=bk["unit"], positions=bk["positions"],
                                   key=f"{bid}:{hash(json.dumps(bk['positions']))}:{bk['unit']}")


def get(path: str, q: dict):
    global _universe_gz
    one = lambda k, d="": q.get(k, [d])[0]  # noqa: E731
    if path == "/api/universe":
        with _lock:
            if _universe_gz is None:
                with _elock:
                    _universe_gz = gzip.compress(json.dumps(engine.universe(), ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 5)
        return Raw(_universe_gz, "application/json; charset=utf-8", gz=True)
    if path == "/api/status":
        return engine.status()
    if path == "/api/store":
        return dict(path=store.path(), n=len(store.list_baskets()), trash=len(store.list_baskets(trash=True)))
    if path == "/api/baskets":
        return list_baskets(trash=one("trash") == "1")
    if path == "/api/baskets/summary":
        return basket_summaries()
    if path == "/api/ideas":
        return ideas.get(one("uni", "t500"), int(one("n", "30") or 30))
    if path == "/api/basket":
        return read_basket(one("id"), one("version"))
    if path == "/api/basket/history":
        return store.history(one("id"))
    if path == "/api/basket/csv":
        return Raw(("\ufeff" + store.to_csv(one("id"), int(one("version")) if one("version") else None)).encode("utf-8"), "text/csv; charset=utf-8")
    if path == "/api/report/req":
        body = _report_reqs.get(one("token"))
        if not body:
            raise ValueError("expired")
        return body
    raise FileNotFoundError(path)


_STORE = dict(save=lambda b: save_basket(b), rename=lambda b: store.rename(b.get("id"), b.get("name")),
              duplicate=lambda b: store.duplicate(b.get("id"), b.get("name")), note=lambda b: store.set_note(b.get("id"), b.get("note")),
              delete=lambda b: store.delete(b.get("id")), restore=lambda b: store.restore(b.get("id")),
              purge=lambda b: store.purge(b.get("id")), revert=lambda b: store.revert(b.get("id"), b.get("version")))


def post(path: str, body: dict, port: int):
    if path in ("/api/analyze", "/api/compare", "/api/optimize", "/api/group"):
        _bench(body)
        if path == "/api/compare":
            return compare(body)
        with _elock:
            return dict(analyze=engine.analyze, optimize=engine.optimize, group=engine.group_detail)[path[5:]](body)
    if path == "/api/trades":
        _bench(body.get("to"))
        if body.get("from_id"):                  # current holdings = a saved basket
            bk = read_basket(str(body["from_id"]))
            k = 1e6 if bk["unit"] == "jpy" else 1

            def num(v):
                try:
                    return float(str(v).replace(",", "")) * k
                except ValueError:
                    return None

            body["from"] = dict(positions=[[c, num(v)] for c, v in bk["positions"]], unit=bk["unit"],
                                notional=body.get("from_notional") or (body.get("to") or {}).get("notional") or 1e9, name=bk["name"])
        with _elock:
            res = engine.trades(body)
        res["from_name"] = (body.get("from") or {}).get("name")
        return res
    if path.startswith("/api/basket/") and path[12:] in _STORE:
        return _STORE[path[12:]](body)
    if path == "/api/report/pdf":
        return Raw(report_pdf(body, port), "application/pdf")
    raise FileNotFoundError(path)


def start(watch: int = 60, reload: bool = False):
    """Load the panel and start the background work."""
    got = store.import_dir(BASKETS)
    if got:
        print(f"  baskets: imported {len(got)} from data\\baskets into the library: {', '.join(got)}", flush=True)
    d = engine.load(force=reload)
    print(f"  baskets: {d.N:,} names × {d.T} business days as of {d.asof} ({'cache' if d.from_cache else 'DB scan'} {d.load_sec:.2f}s)", flush=True)
    if watch > 0:
        threading.Thread(target=_watch, args=(max(5, watch),), daemon=True).start()
    _warm()
