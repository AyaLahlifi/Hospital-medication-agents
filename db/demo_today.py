"""Prepare a fresh demo database whose simulation date is TODAY (the day of the presentation).

    python db/demo_today.py            # today's date
    python db/demo_today.py 2027-01-15 # or a chosen date

What it does, in this order:
  1. copies the current db/hospital.db into db/backups/ (nothing is lost);
  2. rebuilds the database from the CSV files (same as `python db/seed.py --reset`);
  3. moves every date of the dataset by the same number of days, so that the simulation
     starts on the chosen day: SIMULATION_DATE, lot expiry dates, expected needs, request
     times and the seed history. Quantities, thresholds and rules are unchanged, so the
     agents give exactly the same proposals as with the original dates. The menu shows Day 1.
The dashboard itself never resets the database: this is a command-line step done on purpose.
"""
import contextlib
import io
import shutil
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents.stock_agent import seed_database  # noqa: E402
from config import DB_PATH  # noqa: E402

DATE_COLUMNS = (("stock_batch", "expiry_date"), ("expected_need", "expected_date"),
                ("request", "timestamp"), ("history", "timestamp"))


def shift(text, days):
    """'2026-10-11' or '2026-10-11T09:00:00' moved by `days` days (time of day kept)."""
    head, tail = str(text)[:10], str(text)[10:]
    return (date.fromisoformat(head) + timedelta(days=days)).isoformat() + tail


def prepare(target=None, db_path=DB_PATH):
    target = target or date.today()
    db_path = Path(db_path)
    if db_path.exists():
        backups = db_path.parent / "backups"
        backups.mkdir(exist_ok=True)
        copy = backups / f"{datetime.now():%Y%m%d-%H%M%S}-before-demo-hospital.db"
        shutil.copy2(db_path, copy)
        print(f"Backup: {copy}")
    with contextlib.redirect_stdout(io.StringIO()):
        seed_database(reset=True, db_path=db_path)
    with contextlib.closing(sqlite3.connect(db_path)) as conn, conn:
        start = date.fromisoformat(conn.execute(
            "SELECT value FROM config WHERE parameter = 'SIMULATION_DATE'").fetchone()[0])
        days = (target - start).days
        for table, column in DATE_COLUMNS:
            rows = conn.execute(f"SELECT rowid, {column} FROM {table} WHERE {column} IS NOT NULL").fetchall()
            conn.executemany(f"UPDATE {table} SET {column} = ? WHERE rowid = ?",
                             [(shift(value, days), rowid) for rowid, value in rows])
        conn.execute("UPDATE config SET value = ? WHERE parameter = 'SIMULATION_DATE'", (target.isoformat(),))
        # Day 1 of the menu and of the agent messages (read by dashboard.data / dashboard.timeline).
        conn.execute("DELETE FROM config WHERE parameter = 'SIMULATION_START'")
        conn.execute("INSERT INTO config (parameter, value, description) VALUES ('SIMULATION_START', ?, "
                     "'Day 1 of the demo (db/demo_today.py)')", (target.isoformat(),))
    print(f"Demo database ready: simulation day 1 = {target.isoformat()} ({db_path})")
    return days


if __name__ == "__main__":
    prepare(date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else None)
