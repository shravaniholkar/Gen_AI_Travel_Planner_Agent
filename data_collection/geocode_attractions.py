"""
geocode_attractions.py - add latitude/longitude to attractions that have none (OpenStreetMap Nominatim).
Run after wikivoyage_scraper.py:   python geocode_attractions.py
Only touches rows without coordinates, so it is safe to run again.

Order of attempts for each place
  1. "name, city"                         (coords_source = osm_name)
  2. "name, address, city"                (osm_name)
  3. names like "Ambrai @ Amet Haveli Hotel": search the hotel after the @   (osm_hotel, approximate)
  4. a part of a bigger complex, e.g. "Badi Mahal" in the "Udaipur City Palace": copy the coordinates of
     the first 'see' place whose name occurs in the description or is the complex itself (parent_place)
"""
import re
import sqlite3

import geocode_hotels as g          # reuses lookup(): India bounds check, polite delay, User-Agent

import pathlib as _pl
DB_NAME = str(_pl.Path(__file__).resolve().parents[1] / "database" / "travel.db")   # the one database
PARENT_WORDS = ("palace", "fort", "complex", "haveli", "mahal")          # a big building / complex
PART_WORDS = ("mahal", "vilas", "chowk", "bhawan", "bhavan", "hall", "diwan", "durbar", "darbar",
              "zenana", "palace", "mandir", "gate", "pol")                       # a part of a building
MAX_GAP = 6                                                                      # list positions


def clean_name(name):
    name = re.sub(r"\(.*?\)", "", name)
    return name.split("@")[0].strip()


def main():
    conn = sqlite3.connect(DB_NAME)
    if "coords_source" not in [r[1] for r in conn.execute("PRAGMA table_info(attractions)")]:
        conn.execute("ALTER TABLE attractions ADD COLUMN coords_source TEXT")
    # undo the guesses of an earlier version of this script, then redo them with the stricter rule
    conn.execute("UPDATE attractions SET latitude=NULL, longitude=NULL, coords_source=NULL "
                 "WHERE coords_source='parent_place'")
    conn.commit()
    rows = conn.execute("SELECT id, name, address, city, category, page_rank FROM attractions "
                        "WHERE latitude IS NULL OR longitude IS NULL").fetchall()
    print(f"{len(rows)} attractions need coordinates.")
    found = 0
    for row_id, name, address, city, category, rank in rows:
        base = clean_name(name)
        attempts = [(f"{base}, {city}, India", "osm_name")]
        if address:
            attempts.append((f"{base}, {address}, {city}, India", "osm_name"))
        if "@" in name:
            hotel = name.split("@", 1)[1].strip()
            attempts.append((f"{hotel}, {city}, India", "osm_hotel"))
        for query, source in attempts:
            coords = g.lookup(query)
            if coords:
                break
        else:
            coords, source = None, None

        if coords is None and category == "see" and any(w in name.lower().split() or w in name.lower() for w in PART_WORDS):
            # Wikivoyage lists the parts of a complex right after the complex itself, so take the
            # closest earlier (within a few positions) 'see' place that is a palace/fort/complex and already has coordinates
            for parent_name, lat, lon in conn.execute(
                    "SELECT name, latitude, longitude FROM attractions WHERE city=? AND category='see' "
                    "AND latitude IS NOT NULL AND page_rank < ? AND page_rank >= ? ORDER BY page_rank DESC",
                    (city, rank, rank - MAX_GAP)):
                if any(word in parent_name.lower() for word in PARENT_WORDS):
                    coords, source = (lat, lon), "parent_place"
                    break

        if coords:
            conn.execute("UPDATE attractions SET latitude=?, longitude=?, coords_source=? WHERE id=?",
                         (coords[0], coords[1], source, row_id))
            conn.commit()
            found += 1
            print(f"  ok: {name} -> {coords[0]:.4f}, {coords[1]:.4f} [{source}]")
        else:
            print(f"  ! not found: {name}")
    print(f"Done. {found}/{len(rows)} now have coordinates. Spot-check a few on a map.")
    conn.close()


if __name__ == "__main__":
    main()