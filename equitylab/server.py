"""EquityLab server. Standard library HTTP; data access needs duckdb.

    python server.py                 # http://127.0.0.1:8791/
    python server.py --host 0.0.0.0  # reach it from another device on a network you trust (there is no login)
"""
from __future__ import annotations

import argparse
import gzip
import json
import mimetypes
import os
import sys
import socket
import threading
import time
import webbrowser
import zlib
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import config
from . import charts
from . import day
from . import events
from . import factors
from . import lines as baskets
from . import dbview
from .basket import api as basket_api
from . import market
from . import screen
from . import stock
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = config.WEB
_uni_gz: bytes | None = None
_lock = threading.Lock()
_BOOT = f"{time.time_ns():x}"                    # part of every data ETag: a restart makes the browser fetch again
# Database connections belong to threads and are slow to open. The HTTP server starts a thread per connection, so the
# queries run on these few threads instead, which keep their connections (and SQLite's page cache) warm.
_db = ThreadPoolExecutor(4, thread_name_prefix="db")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "EquityLab/1.0"
    wbufsize = 1 << 16

    def setup(self):
        super().setup()
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, body: bytes, ctype: str, gz: bool = False, etag: str = ""):
        """With an etag the browser keeps a copy and asks each time whether it is still current (304, no body)."""
        if etag and self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return self.wfile.flush()
        if not gz and len(body) > 1400 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body, gz = gzip.compress(body, 1), True
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache" if etag else "no-store")
        if etag:
            self.send_header("ETag", etag)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), "application/json; charset=utf-8")

    def _basket(self, call) -> None:
        """A request under /basket/api/: the basket module answers it once its panel is loaded."""
        if not _basket_ready.is_set():
            return self._send(503, b"Baskets are still loading; try again in a few seconds.", "text/plain")
        try:
            r = call()
            return self._send(200, r.body, r.ctype, gz=r.gz) if isinstance(r, basket_api.Raw) else self._json(r)
        except FileNotFoundError as e:
            return self._json(dict(error=f"Not found: {e}"), 404 if str(e).startswith("/api/") else 400)
        except ValueError as e:
            return self._json(dict(error=str(e)), 400)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            return self._json(dict(error=f"{type(e).__name__}: {e}"), 500)

    def do_POST(self):
        u = urlparse(self.path)
        if not u.path.startswith("/basket/api/"):
            return self._send(404, b"not found", "text/plain")
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        self._basket(lambda: basket_api.post(u.path[7:], body, self.server.server_address[1]))

    def do_GET(self):
        global _uni_gz
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path.startswith("/basket/api/"):
            return self._basket(lambda: basket_api.get(u.path[7:], q))
        if u.path == "/basket":                    # the page asks for api/… relative to its own folder
            self.send_response(301)
            self.send_header("Location", "/basket/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return self.wfile.flush()
        try:
            if u.path == "/api/universe":
                with _lock:
                    if _uni_gz is None:
                        rows = [[x["code"], x["name"], x["name_jp"], x["sector"], x["market"]] for x in stock.universe()]
                        _uni_gz = gzip.compress(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 5)
                return self._send(200, _uni_gz, "application/json; charset=utf-8", gz=True, etag=f'"{_BOOT}-u"')
            if u.path == "/api/stock":
                ver, body = _db.submit(stock.detail_gz, q.get("code", [""])[0]).result()
                return self._send(200, body, "application/json; charset=utf-8", gz=True, etag=f'"{_BOOT}-{ver}"')
            if u.path == "/api/screener":
                body = screen.table_gz()           # not on _db: a rebuild takes seconds and would hold the stock pages up
                return self._send(200, body, "application/json; charset=utf-8", gz=True, etag=f'"{zlib.crc32(body):x}-{len(body):x}"')
            if u.path == "/api/bars":
                codes = [c for c in q.get("codes", [""])[0].split(",") if c]
                return self._json(_db.submit(charts.bars, codes, int(q.get("days", ["250"])[0]), q.get("kind", ["stock"])[0]).result())
            if u.path == "/api/day":
                return self._json(day.facts(q.get("date", [""])[0] or None, q.get("uni", ["t500"])[0]))
            if u.path == "/api/calendar":
                return self._json(events.calendar(q.get("from", [""])[0] or None, q.get("to", [""])[0] or None, q.get("uni", ["t500"])[0]))
            if u.path == "/api/baskets":
                return self._json(_db.submit(baskets.listing).result())
            if u.path == "/api/lines":
                return self._json(_db.submit(baskets.lines, [t for t in q.get("items", [""])[0].split(",") if t.strip()], int(q.get("days", ["250"])[0])).result())
            if u.path == "/api/db":
                o = dict(_db.submit(dbview.overview).result())
                o["factor_days"] = factors.kept()
                return self._json(o)
            if u.path == "/api/db/sample":
                return self._json(_db.submit(dbview.sample, q.get("dataset", [""])[0], q.get("key", [""])[0], int(q.get("n", ["60"])[0])).result())
            if u.path == "/api/db/dates":
                return self._json(_db.submit(dbview.by_date, q.get("dataset", [""])[0], int(q.get("n", ["120"])[0])).result())
            if u.path == "/api/factors":
                return self._json(factors.table(q.get("uni", ["t500"])[0]))
            if u.path == "/api/market":
                return self._json(market.overview())
            if u.path == "/api/screens":
                return self._json(_db.submit(stock.screens).result())
            if u.path == "/api/status":
                return self._json(_db.submit(stock.status).result())
            rel = (u.path + "index.html" if u.path.endswith("/") else u.path).lstrip("/")
            path = os.path.normpath(os.path.join(STATIC, rel))
            if not path.startswith(STATIC) or not os.path.isfile(path):
                return self._send(404, b"not found", "text/plain")
            st = os.stat(path)
            with open(path, "rb") as f:
                body = f.read()
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            return self._send(200, body, ctype, etag=f'"{st.st_mtime_ns:x}-{st.st_size:x}"')
        except ValueError as e:
            return self._json(dict(error=str(e)), 400)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            return self._json(dict(error=f"{type(e).__name__}: {e}"), 500)


def _warm_db():
    """One stock page on each database thread: loads the drivers, TOPIX and the connections before the first visit."""
    def one(code):
        try:
            stock.detail_gz(code)
        except Exception:  # noqa: BLE001  only a warm-up
            pass
    for f in [_db.submit(one, c) for c in ("7203", "6758", "8306", "9984")]:
        f.result()


_basket_ready = threading.Event()


def _start_basket(reload: bool = False):
    try:
        basket_api.start(reload=reload)
        _basket_ready.set()
    except Exception as e:  # noqa: BLE001  the other pages work without it
        print(f"  baskets not loaded: {type(e).__name__}: {e}", flush=True)


def _warm():
    """Build the screener table in the background so the first visit does not wait for it."""
    _warm_db()
    try:
        market.overview()
    except Exception as e:  # noqa: BLE001  the page builds it on demand
        print(f"  market page not built: {type(e).__name__}: {e}", flush=True)
    try:
        t = screen.table()
        print(f"  screener: {t['counts']['listings']:,} listings as of {t['asof']}", flush=True)
        day.facts()                                # reads the price panel: the Day page then opens at once
        factors.table()
    except Exception as e:  # noqa: BLE001  the stock pages work without it
        print(f"  screener not built: {type(e).__name__}: {e}", flush=True)


def main():
    ap = argparse.ArgumentParser(description="EquityLab — market, stocks, factors and baskets")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--no-open", action="store_true", help="do not open the browser automatically")
    ap.add_argument("--reload", action="store_true", help="discard the basket panel cache and read the database again")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    print("Loading the universe ...", flush=True)
    n = len(stock.universe())
    st = stock.status()
    src = "J-Quants archive" if st["mode"] == "archive" else f"BloombergDB ({st['paths']['bbg']})"
    print(f"  {n:,} listings from the {src}; prices to {st['archive'].get('prices') or st['bbg']}; collected margin to {st['collected']['margin']['last']}", flush=True)
    threading.Thread(target=_warm, daemon=True).start()
    threading.Thread(target=events.refresh, daemon=True).start()      # this week's published dates for the Calendar page
    threading.Thread(target=_start_basket, args=(a.reload,), daemon=True).start()
    srv = Server((a.host, a.port), Handler)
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
