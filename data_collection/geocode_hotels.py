"""
geocode_hotels.py - add latitude and longitude to the hotels in travel.db that have none.

Some hotels come with coordinates from MakeMyTrip, others do not. For those we ask
OpenStreetMap Nominatim (free). Its rule: at most 1 request per second, so we wait.

Run it after scraper.py:   python geocode_hotels.py
It only touches hotels without coordinates, so it is safe to run again.
"""
import json
import sqlite3
import time
import urllib.parse
import urllib.request

import pathlib as _pl
DB_NAME = str(_pl.Path(__file__).resolve().parents[1] / "database" / "travel.db")   # the one database
URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "travel-planner-student-project/1.0"   # Nominatim wants an app name, not a browser name
DELAY = 1.2                                          # seconds between requests
INDIA = (6.0, 38.0, 68.0, 98.0)                      # lat_min, lat_max, lon_min, lon_max


def lookup(query):
    """Ask Nominatim for one place. Return (lat, lon), or None if not found."""
    params = urllib.parse.urlencode({"q": query, "format": "jsonv2", "limit": 1, "countrycodes": "in"})
    request = urllib.request.Request(f"{URL}?{params}", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            results = json.loads(response.read().decode("utf-8"))
    except Exception as error:
        print(f"  ! request failed: {error}")
        results = []
    time.sleep(DELAY)

    if not results:
        return None
    lat, lon = float(results[0]["lat"]), float(results[0]["lon"])
    if INDIA[0] <= lat <= INDIA[1] and INDIA[2] <= lon <= INDIA[3]:   # reject places outside India
        return lat, lon
    return None


def main():
    conn = sqlite3.connect(DB_NAME)
    hotels = conn.execute(
        "SELECT id, name, area, city FROM hotels WHERE latitude IS NULL OR longitude IS NULL"
    ).fetchall()
    print(f"{len(hotels)} hotels need coordinates.")

    found = 0
    for hotel_id, name, area, city in hotels:
        # most exact first; the last one finds only the area, so it is only approximate
        attempts = [
            (f"{name}, {area}, {city}, India" if area else None, "osm_name"),
            (f"{name}, {city}, India", "osm_name"),
            (f"{area}, {city}, India" if area else None, "osm_area_only"),
        ]
        for query, source in attempts:
            if not query:
                continue
            coords = lookup(query)
            if coords:
                conn.execute(
                    "UPDATE hotels SET latitude = ?, longitude = ?, coords_source = ? WHERE id = ?",
                    (coords[0], coords[1], source, hotel_id))
                conn.commit()
                found += 1
                note = "  (approximate: only the area was found)" if source == "osm_area_only" else ""
                print(f"  ok: {name} -> {coords[0]:.4f}, {coords[1]:.4f}{note}")
                break
        else:
            print(f"  ! not found: {name} | {area}")

    print(f"Done. {found}/{len(hotels)} hotels now have coordinates. "
          "Spot-check a few on a map: a wrong match is possible.")
    conn.close()


if __name__ == "__main__":
    main()