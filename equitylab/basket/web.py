"""BasketLab server. Standard library only (no pip needed; runs on an offline machine).

    python server.py                 # http://127.0.0.1:8790/
    python server.py --host 0.0.0.0  # reach it from Tailscale etc.
    python server.py --reload        # discard the cache and re-read BloombergDB
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import mimetypes
import os
import re
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .. import config
from . import detail
from . import ideas
from . import market
from . import engine
from . import store
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(config.WEB, "basket")
BASKETS = config.BASKET_IMPORT
_NAME_RE = re.compile(r"^[\w\-ぁ-んァ-ヶー一-龠 ]{1,60}$")
_universe_gz: bytes | None = None
_report_reqs: dict[str, dict] = {}


def _find_browser() -> str | None:
    """Browser used for PDF rendering (Edge → Chrome). None if not found (printing from the screen is the fallback)."""
    cands = [(os.environ.get("EQUITYLAB_BROWSER") or os.environ.get("BASKETLAB_BROWSER")) or ""]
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
    tmp = tempfile.mkdtemp(prefix="basketlab_pdf_")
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
    """BloombergDB's own baskets folder (shared with its backtest). Read-only for BasketLab."""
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


_mkt_cache: dict = {}


def market_view() -> dict:
    """Factor returns and the relations between the stored baskets (cached until a basket or the data changes)."""
    bl = list_baskets()
    key = (engine.D.key, tuple((b["id"], b.get("version"), b.get("updated")) for b in bl))
    if _mkt_cache.get("key") == key:
        return _mkt_cache["val"]
    items = []
    for b in bl:
        try:
            bk = read_basket(b["id"])
            q = _req_of(bk)
            items.append(dict(id=b["id"], name=b["name"], src=b.get("src"), unit=q["unit"], positions=q["positions"], notional=q["notional"]))
        except Exception:  # noqa: BLE001
            continue
    with _elock:
        val = dict(factors=market.factors(), baskets=market.baskets(items), asof=engine.D.asof)
    _mkt_cache.update(key=key, val=val)
    return val


def save_basket(body: dict) -> dict:
    return store.save(body.get("name"), body.get("unit") or "weight", body.get("positions"), body.get("notional"), body.get("note"),
                      asof=body.get("asof"))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second process bind a port that is already served, and requests then reach either one.
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request, client_address):
        """A browser that closes its connection early is not an error worth a stack trace."""
        if isinstance(sys.exc_info()[1], (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "BasketLab/1.0"
    wbufsize = 1 << 16          # send headers and body in one write (avoids the 40 ms Nagle + delayed-ACK wait)

    def setup(self):
        super().setup()
        try:
            import socket
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, body: bytes, ctype: str, gz: bool = False, cache: str = "no-store", etag: str = ""):
        if not gz and len(body) > 1400 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body, gz = gzip.compress(body, 1), True
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        if etag:
            self.send_header("ETag", etag)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self):
        global _universe_gz
        u = urlparse(self.path)
        try:
            if u.path == "/api/universe":
                with _lock:
                    if _universe_gz is None:
                        with _elock:
                            _universe_gz = gzip.compress(
                                json.dumps(engine.universe(), ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 5)
                return self._send(200, _universe_gz, "application/json; charset=utf-8", gz=True)
            if u.path == "/api/status":
                return self._json(engine.status())
            q = parse_qs(u.query)
            if u.path == "/api/baskets":
                return self._json(list_baskets(trash=q.get("trash", [""])[0] == "1"))
            if u.path == "/api/market":
                return self._json(market_view())
            if u.path == "/api/baskets/summary":
                return self._json(basket_summaries())
            if u.path == "/api/ideas":
                return self._json(ideas.get(q.get("uni", ["t500"])[0], int(q.get("n", ["30"])[0] or 30)))
            if u.path == "/api/basket":
                return self._json(read_basket(q.get("id", [""])[0], q.get("version", [""])[0]))
            if u.path == "/api/basket/history":
                return self._json(store.history(q.get("id", [""])[0]))
            if u.path == "/api/basket/csv":
                return self._send(200, ("\ufeff" + store.to_csv(q.get("id", [""])[0], int(q["version"][0]) if q.get("version") else None)).encode("utf-8"), "text/csv; charset=utf-8")
            if u.path == "/api/store":
                return self._json(dict(path=store.path(), n=len(store.list_baskets()), trash=len(store.list_baskets(trash=True))))
            if u.path == "/api/report/req":
                body = _report_reqs.get(parse_qs(u.query).get("token", [""])[0])
                return self._json(body if body else dict(error="expired"), 200 if body else 400)
            rel = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            path = os.path.normpath(os.path.join(STATIC, rel))
            if not path.startswith(STATIC) or not os.path.isfile(path):
                return self._send(404, b"not found", "text/plain")
            st = os.stat(path)                       # the browser keeps a copy and asks each time whether it is still current
            etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return self.wfile.flush()
            with open(path, "rb") as f:
                body = f.read()
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            return self._send(200, body, ctype, cache="no-cache", etag=etag)
        except (FileNotFoundError, ValueError) as e:
            return self._json(dict(error=str(e)), 400)
        except Exception as e:  # noqa: BLE001
            return self._json(dict(error=f"{type(e).__name__}: {e}"), 500)

    def do_POST(self):
        u = urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            if u.path in ("/api/trades", "/api/optimize", "/api/group", "/api/stock"):
                tgt = body.get("to") if u.path == "/api/trades" else body
                bid = str((tgt or {}).get("bench") or "")
                if bid.startswith("basket:"):
                    bk = read_basket(bid[7:])
                    tgt["bench_basket"] = dict(id=bid, name=bk["name"], unit=bk["unit"], positions=bk["positions"],
                                               key=f"{bid}:{hash(json.dumps(bk['positions']))}:{bk['unit']}")
                if u.path == "/api/optimize":
                    with _elock:
                        return self._json(engine.optimize(body))
                if u.path == "/api/group":
                    with _elock:
                        return self._json(engine.group_detail(body))
                if u.path == "/api/stock":
                    with _elock:
                        return self._json(engine.stock_detail(body))
                if body.get("from_id"):                  # current holdings = a saved basket
                    bk = read_basket(str(body["from_id"]))
                    k = 1e6 if bk["unit"] == "jpy" else 1

                    def num(v):
                        try:
                            return float(str(v).replace(",", "")) * k
                        except ValueError:
                            return None

                    body["from"] = dict(positions=[[c, num(v)] for c, v in bk["positions"]], unit=bk["unit"],
                                        notional=body.get("from_notional") or (tgt or {}).get("notional") or 1e9, name=bk["name"])
                with _elock:
                    res = engine.trades(body)
                res["from_name"] = (body.get("from") or {}).get("name")
                return self._json(res)
            if u.path in ("/api/analyze", "/api/compare"):
                bid = str(body.get("bench") or "")
                if bid.startswith("basket:"):            # use a saved basket as the benchmark
                    bk = read_basket(bid[7:])
                    body["bench_basket"] = dict(id=bid, name=bk["name"], unit=bk["unit"], positions=bk["positions"],
                                                key=f"{bid}:{hash(json.dumps(bk['positions']))}:{bk['unit']}")
                if u.path == "/api/compare":
                    return self._json(compare(body))
                with _elock:
                    res = engine.analyze(body)
                return self._json(res)
            if u.path == "/api/basket/save":
                return self._json(save_basket(body))
            if u.path == "/api/basket/rename":
                return self._json(store.rename(body.get("id"), body.get("name")))
            if u.path == "/api/basket/duplicate":
                return self._json(store.duplicate(body.get("id"), body.get("name")))
            if u.path == "/api/basket/note":
                return self._json(store.set_note(body.get("id"), body.get("note")))
            if u.path == "/api/basket/delete":
                return self._json(store.delete(body.get("id")))
            if u.path == "/api/basket/restore":
                return self._json(store.restore(body.get("id")))
            if u.path == "/api/basket/purge":
                return self._json(store.purge(body.get("id")))
            if u.path == "/api/basket/revert":
                return self._json(store.revert(body.get("id"), body.get("version")))
            if u.path == "/api/report/pdf":
                return self._send(200, report_pdf(body, self.server.server_address[1]), "application/pdf")
            return self._json(dict(error="not found"), 404)
        except FileNotFoundError as e:
            return self._json(dict(error=f"Not found: {e}"), 400)
        except ValueError as e:
            return self._json(dict(error=str(e)), 400)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            return self._json(dict(error=f"{type(e).__name__}: {e}"), 500)


def start(watch: int = 60, reload: bool = False):
    """Load the panel and start the background work; the EquityLab server then hands /basket/… requests to Handler."""
    got = store.import_dir(BASKETS)
    if got:
        print(f"  baskets: imported {len(got)} from baskets\\ into the library: {', '.join(got)}", flush=True)
    d = engine.load(force=reload)
    print(f"  baskets: {d.N:,} names × {d.T} business days as of {d.asof} ({'cache' if d.from_cache else 'DB scan'} {d.load_sec:.2f}s)", flush=True)
    if watch > 0:
        threading.Thread(target=_watch, args=(max(5, watch),), daemon=True).start()
    _warm()


def main():
    ap = argparse.ArgumentParser(description="BasketLab — basket analysis and construction")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--reload", action="store_true", help="ignore the cache and re-read from BloombergDB")
    ap.add_argument("--no-open", action="store_true", help="do not open the browser automatically")
    ap.add_argument("--watch", type=int, default=60, metavar="SEC",
                    help="poll the database every SEC seconds and reload when it has changed (0 = off; default 60)")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    got = store.import_dir(BASKETS)                      # one-time: bring CSV baskets saved by earlier versions into the library
    if got:
        print(f"Imported {len(got)} basket(s) from baskets\\ into the library: {', '.join(got)}", flush=True)
    try:
        srv = Server((a.host, a.port), Handler)          # before the load: a taken port is reported at once
    except OSError as e:
        print(f"Cannot start: port {a.port} on {a.host} is already in use ({e}).\n"
              f"BasketLab may already be running at http://{'127.0.0.1' if a.host in ('0.0.0.0', '') else a.host}:{a.port}/ - "
              f"use it, stop it, or pick another port: python server.py --port {a.port + 1}", flush=True)
        sys.exit(1)
    print("Loading BloombergDB ...", flush=True)
    d = engine.load(force=a.reload)
    print(f"  {d.N:,} names × {d.T} business days  as of {d.asof}  "
          f"({'cache' if d.from_cache else 'DB scan'} {d.load_sec:.2f}s)", flush=True)
    if a.watch > 0:
        threading.Thread(target=_watch, args=(max(5, a.watch),), daemon=True).start()
    _warm()
    url = f"http://{'127.0.0.1' if a.host in ('0.0.0.0', '') else a.host}:{a.port}/"
    print(f"  {url}   (Ctrl+C to stop)", flush=True)
    if not a.no_open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped")


if __name__ == "__main__":
    main()
