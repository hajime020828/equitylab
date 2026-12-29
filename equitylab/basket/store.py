"""Basket library: a small SQLite database (standard library only).

Every save of a basket whose content changed adds a version, so nothing is lost by overwriting: any earlier version can
be opened or restored. Delete moves a basket to the trash (restorable); purge removes it for good.

    file      data\\baskets.db   (env EQUITYLAB_BASKET_STORE overrides the path)
    baskets   one row per basket: name (unique among live baskets), note, created / updated / deleted timestamps
    versions  one row per saved version: unit, notional, positions as JSON [[code, quantity-or-null], ...], and asof —
              the date on which the weights (or yen amounts) hold, when the basket has one (see README, "Weights as of")

Quantities are stored exactly as typed in the editor, in the editor's unit:
    unit 'shares' → shares · 'weight' → relative weights (blank = equal) · 'jpy' → JPY mn.   Negative = short.

CLI (backup and bulk work):
    python store.py list
    python store.py export DIR          # one CSV per basket (code,<unit column>) + baskets.json with everything
    python store.py import FILE.csv [--name NAME]
    python store.py restore-json baskets.json
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sqlite3
import sys
import threading
import time

from .. import config

HERE = os.path.dirname(os.path.abspath(__file__))
NAME_RE = re.compile(r"^[\w\-ぁ-んァ-ヶー一-龠 .()&+]{1,60}$")
UNITS = ("shares", "weight", "jpy")
UNIT_COL = {"shares": "shares", "weight": "weight", "jpy": "notional"}
_lock = threading.RLock()
_SCHEMA = """
CREATE TABLE IF NOT EXISTS baskets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_baskets_live_name ON baskets(name) WHERE deleted_at IS NULL;
CREATE TABLE IF NOT EXISTS versions (
    basket_id INTEGER NOT NULL REFERENCES baskets(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    saved_at TEXT NOT NULL,
    unit TEXT NOT NULL,
    notional REAL,
    n INTEGER NOT NULL,
    positions TEXT NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (basket_id, version)
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""


def path() -> str:
    return os.environ.get("EQUITYLAB_BASKET_STORE") or os.environ.get("BASKETLAB_STORE") or config.BASKET_STORE


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _conn() -> sqlite3.Connection:
    p = path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    c = sqlite3.connect(p, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.executescript(_SCHEMA)
    if "asof" not in {r["name"] for r in c.execute("PRAGMA table_info(versions)")}:      # databases made before 2026-12
        c.execute("ALTER TABLE versions ADD COLUMN asof TEXT")
    return c


_DATE_RE = re.compile(r"^\d{4}-\d\d-\d\d$")


def _asof(unit, asof):
    """The weights date as YYYY-MM-DD, or None. A share count holds on any date, so it never carries one."""
    asof = str(asof or "").strip()
    if not asof or unit == "shares":
        return None
    if not _DATE_RE.match(asof):
        raise ValueError("The weights date must be YYYY-MM-DD")
    return asof


def check_name(name) -> str:
    name = str(name or "").strip()
    if not NAME_RE.match(name) or "/" in name or name.startswith("bbg"):
        raise ValueError("Use 1-60 letters, digits, spaces or - _ . ( ) & + for the name (it cannot start with 'bbg')")
    return name


def _clean(positions) -> list:
    """[[code, quantity-or-None], ...] with codes upper-cased, blank rows dropped, order kept."""
    out = []
    for row in positions or []:
        if not row:
            continue
        code = str(row[0] or "").strip().upper()
        if not code:
            continue
        v = row[1] if len(row) > 1 else None
        if v in ("", None):
            v = None
        else:
            try:
                v = float(str(v).replace(",", ""))
            except ValueError:
                v = None
        out.append([code, v])
    return out


def _live(c, name):
    return c.execute("SELECT * FROM baskets WHERE name = ? AND deleted_at IS NULL", (name,)).fetchone()


def _need(c, name):
    b = _live(c, name)
    if b is None:
        raise FileNotFoundError(name)
    return b


def _latest(c, bid):
    return c.execute("SELECT * FROM versions WHERE basket_id = ? ORDER BY version DESC LIMIT 1", (bid,)).fetchone()


def list_baskets(trash: bool = False) -> list[dict]:
    with _lock, _conn() as c:
        rows = c.execute(
            f"""SELECT b.id AS bid, b.name, b.note, b.created_at, b.updated_at, b.deleted_at, v.unit, v.n, v.notional, v.version, v.asof,
                       (SELECT COUNT(*) FROM versions x WHERE x.basket_id = b.id) AS versions
                FROM baskets b JOIN versions v ON v.basket_id = b.id
                 AND v.version = (SELECT MAX(version) FROM versions y WHERE y.basket_id = b.id)
                WHERE b.deleted_at IS {'NOT' if trash else ''} NULL
                ORDER BY {'b.deleted_at DESC' if trash else 'b.updated_at DESC'}""").fetchall()
        return [dict(id=(f"trash:{r['bid']}" if trash else r["name"]), name=r["name"], src="local", unit=r["unit"], n=r["n"], notional=r["notional"],
                     note=r["note"], version=r["version"], versions=r["versions"], created=r["created_at"], updated=r["updated_at"],
                     deleted=r["deleted_at"], asof=r["asof"]) for r in rows]


def get(name: str, version: int | None = None) -> dict:
    with _lock, _conn() as c:
        b = _need(c, name)
        v = (_latest(c, b["id"]) if version is None else
             c.execute("SELECT * FROM versions WHERE basket_id = ? AND version = ?", (b["id"], int(version))).fetchone())
        if v is None:
            raise FileNotFoundError(f"{name} v{version}")
        pos = json.loads(v["positions"])
        return dict(name=b["name"], unit=v["unit"], notional=v["notional"], note=b["note"], version=v["version"], saved=v["saved_at"], asof=v["asof"],
                    positions=[[p[0], "" if p[1] is None else (repr(int(p[1])) if float(p[1]).is_integer() else repr(p[1]))] for p in pos])


def save(name, unit, positions, notional=None, note=None, comment="", asof=None) -> dict:
    """Create the basket, or add a version when the content (unit, notional, positions, weights date) differs from the latest one."""
    name = check_name(name)
    if unit not in UNITS:
        raise ValueError(f"unit must be one of {UNITS}")
    pos = _clean(positions)
    if not pos:
        raise ValueError("The basket is empty")
    blob = json.dumps(pos, separators=(",", ":"))
    notional = float(notional) if notional not in (None, "") else None
    asof = _asof(unit, asof)
    now = _now()
    with _lock, _conn() as c:
        b = _live(c, name)
        if b is None:
            bid = c.execute("INSERT INTO baskets(name, note, created_at, updated_at) VALUES (?,?,?,?)", (name, note or "", now, now)).lastrowid
            ver, changed, created = 1, True, True
        else:
            bid, created = b["id"], False
            last = _latest(c, bid)
            changed = not (last["unit"] == unit and last["positions"] == blob and (last["notional"] or 0) == (notional or 0)
                           and (last["asof"] or "") == (asof or ""))
            ver = last["version"] + 1 if changed else last["version"]
            if note is not None and note != b["note"]:
                c.execute("UPDATE baskets SET note = ?, updated_at = ? WHERE id = ?", (note, now, bid))
        if changed:
            c.execute("INSERT INTO versions(basket_id, version, saved_at, unit, notional, n, positions, comment, asof) VALUES (?,?,?,?,?,?,?,?,?)",
                      (bid, ver, now, unit, notional, len(pos), blob, comment or "", asof))
            c.execute("UPDATE baskets SET updated_at = ? WHERE id = ?", (now, bid))
    return dict(ok=True, id=name, name=name, version=ver, changed=changed, created=created, n=len(pos))


def rename(name: str, new: str) -> dict:
    new = check_name(new)
    with _lock, _conn() as c:
        b = _need(c, name)
        if new != name and _live(c, new) is not None:
            raise ValueError(f"A basket named '{new}' already exists")
        c.execute("UPDATE baskets SET name = ?, updated_at = ? WHERE id = ?", (new, _now(), b["id"]))
    return dict(ok=True, id=new, name=new)


def set_note(name: str, note: str) -> dict:
    with _lock, _conn() as c:
        b = _need(c, name)
        c.execute("UPDATE baskets SET note = ? WHERE id = ?", (str(note or "")[:500], b["id"]))
    return dict(ok=True, id=name)


def duplicate(name: str, new: str) -> dict:
    src = get(name)
    if any(x["name"] == check_name(new) for x in list_baskets()):
        raise ValueError(f"A basket named '{new}' already exists")
    return save(new, src["unit"], src["positions"], src["notional"], note=src["note"], comment=f"copy of {name} v{src['version']}", asof=src["asof"])


def delete(name: str) -> dict:
    """Move to the trash. The name becomes free again; restore brings the basket back with all its versions."""
    with _lock, _conn() as c:
        b = _need(c, name)
        c.execute("UPDATE baskets SET deleted_at = ? WHERE id = ?", (_now(), b["id"]))
    return dict(ok=True, id=f"trash:{b['id']}", name=name)


def _trash_id(tid) -> int:
    return int(str(tid).split(":", 1)[-1])


def restore(tid) -> dict:
    with _lock, _conn() as c:
        b = c.execute("SELECT * FROM baskets WHERE id = ? AND deleted_at IS NOT NULL", (_trash_id(tid),)).fetchone()
        if b is None:
            raise FileNotFoundError(str(tid))
        name, k = b["name"], 1
        while _live(c, name) is not None:                 # the name was reused meanwhile
            k += 1
            name = f"{b['name']} ({k})"
        c.execute("UPDATE baskets SET deleted_at = NULL, name = ?, updated_at = ? WHERE id = ?", (name, _now(), b["id"]))
    return dict(ok=True, id=name, name=name)


def purge(tid) -> dict:
    """Permanently remove a basket that is in the trash, with all its versions."""
    with _lock, _conn() as c:
        n = c.execute("DELETE FROM baskets WHERE id = ? AND deleted_at IS NOT NULL", (_trash_id(tid),)).rowcount
        if not n:
            raise FileNotFoundError(str(tid))
    return dict(ok=True)


def history(name: str) -> list[dict]:
    with _lock, _conn() as c:
        b = _need(c, name)
        return [dict(version=v["version"], saved=v["saved_at"], unit=v["unit"], n=v["n"], notional=v["notional"], comment=v["comment"], asof=v["asof"])
                for v in c.execute("SELECT * FROM versions WHERE basket_id = ? ORDER BY version DESC", (b["id"],))]


def revert(name: str, version: int) -> dict:
    """Make an earlier version current again (saved as a new version; nothing is erased)."""
    old = get(name, version)
    return save(name, old["unit"], old["positions"], old["notional"], comment=f"restored from v{int(version)}", asof=old["asof"])


def to_csv(name: str, version: int | None = None) -> str:
    b = get(name, version)
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(["code", UNIT_COL[b["unit"]]])
    w.writerows(b["positions"])
    return out.getvalue()


def read_csv_file(p: str) -> dict:
    """Parse a basket CSV: a `code` column (aliases ticker, コード) and at most one quantity column
    (shares / quantity / qty / 株数, or notional / jpy / 金額 in JPY mn, or weight / ウェイト)."""
    text = None
    for enc in ("utf-8-sig", "cp932"):
        try:
            with open(p, encoding=enc, newline="") as f:
                text = f.read()
            break
        except UnicodeDecodeError:
            continue
    rows = list(csv.DictReader(io.StringIO(text or "")))
    cols = {(k or "").strip().lower(): k for k in (rows[0].keys() if rows else [])}
    ck = cols.get("code") or cols.get("ticker") or cols.get("コード")

    def col(*names):
        for nm in names:
            k = cols.get(nm)
            if k and any((r.get(k) or "").strip() for r in rows):
                return k
        return None

    sk, wk, jk = col("shares", "quantity", "qty", "株数"), col("weight", "ウェイト"), col("notional", "jpy", "金額")
    vk, unit = (sk, "shares") if sk else (jk, "jpy") if jk else (wk, "weight") if wk else (None, "weight")
    pos = [[(r.get(ck) or "").strip(), (r.get(vk) or "").strip() if vk else ""] for r in rows if ck and (r.get(ck) or "").strip()]
    return dict(name=os.path.splitext(os.path.basename(p))[0], unit=unit, positions=pos)


def import_dir(d: str, once: bool = True) -> list[str]:
    """Import every *.csv in a folder that is not in the library yet. With once=True the folder is imported a single time
    (recorded in the meta table), so a basket deleted in the library does not come back at the next start."""
    done = []
    if not os.path.isdir(d):
        return done
    key = "imported:" + os.path.abspath(d).lower()
    with _lock, _conn() as c:
        if once and c.execute("SELECT 1 FROM meta WHERE k = ?", (key,)).fetchone():
            return done
        c.execute("INSERT OR REPLACE INTO meta(k, v) VALUES (?, ?)", (key, _now()))
    have = {b["name"] for b in list_baskets()}
    for f in sorted(os.listdir(d)):
        if not f.lower().endswith(".csv") or f[:-4] in have:
            continue
        try:
            b = read_csv_file(os.path.join(d, f))
            save(b["name"], b["unit"], b["positions"], comment=f"imported from {os.path.join(os.path.basename(d), f)}")
            done.append(b["name"])
        except (ValueError, OSError):
            continue
    return done


def dump() -> dict:
    """Everything, including the trash and all versions (for backup)."""
    with _lock, _conn() as c:
        out = []
        for b in c.execute("SELECT * FROM baskets ORDER BY id"):
            vs = [dict(version=v["version"], saved=v["saved_at"], unit=v["unit"], notional=v["notional"], comment=v["comment"], asof=v["asof"],
                       positions=json.loads(v["positions"])) for v in c.execute("SELECT * FROM versions WHERE basket_id = ? ORDER BY version", (b["id"],))]
            out.append(dict(name=b["name"], note=b["note"], created=b["created_at"], updated=b["updated_at"], deleted=b["deleted_at"], versions=vs))
        return dict(exported=_now(), baskets=out)


def main():
    import argparse
    ap = argparse.ArgumentParser(description="BasketLab basket library")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    e = sub.add_parser("export"); e.add_argument("dir")
    i = sub.add_parser("import"); i.add_argument("file"); i.add_argument("--name")
    r = sub.add_parser("restore-json"); r.add_argument("file")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if a.cmd == "list":
        print(path())
        for b in list_baskets():
            print(f"  {b['name']:<32} {b['n']:>4} names  {b['unit']:<6} v{b['version']:<3} {b['updated']}  {b['note']}")
        t = list_baskets(trash=True)
        if t:
            print(f"  trash: {', '.join(x['name'] for x in t)}")
    elif a.cmd == "export":
        os.makedirs(a.dir, exist_ok=True)
        for b in list_baskets():
            with open(os.path.join(a.dir, b["name"] + ".csv"), "w", encoding="utf-8-sig", newline="") as f:
                f.write(to_csv(b["name"]))
        with open(os.path.join(a.dir, "baskets.json"), "w", encoding="utf-8") as f:
            json.dump(dump(), f, ensure_ascii=False, indent=1)
        print(f"{len(list_baskets())} baskets → {a.dir} (CSV of the current version each, plus baskets.json with every version)")
    elif a.cmd == "import":
        b = read_csv_file(a.file)
        print(save(a.name or b["name"], b["unit"], b["positions"], comment=f"imported from {os.path.basename(a.file)}"))
    elif a.cmd == "restore-json":
        with open(a.file, encoding="utf-8") as f:
            d = json.load(f)
        n = 0
        for b in d["baskets"]:
            if b.get("deleted"):
                continue
            for v in b["versions"]:
                save(b["name"], v["unit"], v["positions"], v.get("notional"), note=b.get("note"), comment=v.get("comment") or "restored from backup",
                     asof=v.get("asof"))
                n += 1
        print(f"restored {n} versions")


if __name__ == "__main__":
    main()
