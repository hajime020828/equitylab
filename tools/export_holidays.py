"""Write ref\\holidays.csv from the holiday watch (C:\\Calendar\\holidays.db): the closures of overseas exchanges the Calendar
page shows on a machine that has no holiday watch (the office). Run it at home before copying the folder.

    python tools\\export_holidays.py
"""
import csv
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from equitylab import config, events  # noqa: E402

con = sqlite3.connect(f"file:{config.HOLIDAYS_DB}?mode=ro", uri=True)
rows = con.execute("select exchange, date, kind, coalesce(name, '') from holidays where removed_at is null and date >= ? order by date, exchange",
                   (f"{events.FIRST_YEAR}-01-01",)).fetchall()
con.close()
path = os.path.join(config.REF, "holidays.csv")
with open(path, "w", encoding="utf-8", newline="") as f:
    w = csv.writer(f)
    w.writerow(["exchange", "date", "kind", "name"])
    w.writerows(rows)
by: dict = {}
for ex, d, _, _ in rows:
    by[ex] = max(by.get(ex, ""), d)
print(f"{len(rows)} rows → {path}")
for ex, d in sorted(by.items()):
    print(f"  {ex:<9} to {d}")
