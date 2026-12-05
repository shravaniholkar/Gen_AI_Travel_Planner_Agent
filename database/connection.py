"""database/connection.py - the ONE place that opens travel.db (path comes from config.py)."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import DB_PATH  # noqa: E402


def get_connection():
    """Open travel.db. Rows can be read by column name (row["city"]) or turned into dicts (dict(row))."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn
