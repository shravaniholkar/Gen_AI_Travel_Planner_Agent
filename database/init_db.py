"""
database/init_db.py - prepare travel.db for the app.   Run from anywhere:   python database/init_db.py
Safe to run many times. It
  1. adds the columns the agent code expects but older scrapers did not create (is_active, price_note, ...)
  2. applies schema.sql (users, trips, history, user_preferences, place_history + the places / activities views)
It never deletes or changes existing rows.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from database.connection import get_connection  # noqa: E402

SCHEMA = Path(__file__).resolve().parent / "schema.sql"

# table -> {column: type}   (added only when missing)
EXPECTED = {
    "attractions": {"is_active": "INTEGER DEFAULT 1"},
    "restaurants": {"is_active": "INTEGER DEFAULT 1", "category": "TEXT", "price_note": "TEXT", "meal_price_inr": "REAL",
                    "price_tier": "TEXT", "description": "TEXT", "source_url": "TEXT", "coord_source": "TEXT", "address": "TEXT"},
}


def main():
    conn = get_connection()
    for table, cols in EXPECTED.items():
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if not have:
            print(f"  table {table} not found - skipped")
            continue
        for col, typ in cols.items():
            if col not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
                print(f"  added {table}.{col}")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.commit()
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY 1")]
    print("travel.db ready. Tables:", ", ".join(tables))
    conn.close()


if __name__ == "__main__":
    main()
