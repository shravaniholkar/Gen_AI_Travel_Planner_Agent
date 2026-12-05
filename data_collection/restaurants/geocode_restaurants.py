import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))   # relative files (restaurants.db, jaipur.html) live next to this script
import math
import sqlite3
import time

import requests

DB_PATH = "restaurants.db"
HEADERS = {"User-Agent": "rajasthan-travel-project/1.0 (college project)"}
MAX_KM = 15

CENTERS = {
    "Jaipur":    (26.9124, 75.7873),
    "Udaipur":   (24.5854, 73.7125),
    "Jodhpur":   (26.2389, 73.0243),
    "Jaisalmer": (26.9157, 70.9083),
}


def haversine_km(lat1, lon1, lat2, lon2):
    """Distance in km between two lat/lon points."""
    r = 6371
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def geocode(query):
    """Ask Nominatim for one result. Returns (lat, lon) or None."""
    try:
        r = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": query, "format": "json", "limit": 1, "countrycodes": "in"},
            headers=HEADERS, timeout=30,
        )
        data = r.json() if r.status_code == 200 else []
    except requests.RequestException:
        data = []
    time.sleep(1.1)                      
    if data:
        return float(data[0]["lat"]), float(data[0]["lon"])
    return None


conn = sqlite3.connect(DB_PATH)


try:
    conn.execute("ALTER TABLE restaurants ADD COLUMN coord_source TEXT")
except sqlite3.OperationalError:
    pass
conn.execute("""UPDATE restaurants SET coord_source='Wikivoyage'
                WHERE latitude IS NOT NULL AND coord_source IS NULL""")
conn.commit()

missing = conn.execute(
    "SELECT id, name, city, address FROM restaurants WHERE latitude IS NULL"
).fetchall()
print(f"{len(missing)} restaurants need coordinates. This takes a couple of minutes...\n")

for rid, name, city, address in missing:
    queries = [f"{name}, {city}, Rajasthan, India"]
    if "@" in name:                       
        hotel = name.split("@")[1].strip()
        queries.append(f"{hotel}, {city}, Rajasthan, India")
    if address:
        queries.append(f"{address}, {city}, Rajasthan, India")

    found = None
    for q in queries:
        result = geocode(q)
        if result:
            clat, clon = CENTERS[city]
            if haversine_km(result[0], result[1], clat, clon) <= MAX_KM:
                found = result
                break

    if found:
        conn.execute(
            "UPDATE restaurants SET latitude=?, longitude=?, coord_source=? WHERE id=?",
            (found[0], found[1], "Nominatim (OpenStreetMap)", rid),
        )
        conn.commit()
        print(f"  OK   {city}: {name}")
    else:
        print(f"  --   {city}: {name} (not found)")

print("\n--- COORDINATES AFTER GEOCODING ---")
for city in CENTERS:
    total = conn.execute("SELECT COUNT(*) FROM restaurants WHERE city=?", (city,)).fetchone()[0]
    geo = conn.execute(
        "SELECT COUNT(*) FROM restaurants WHERE city=? AND latitude IS NOT NULL", (city,)
    ).fetchone()[0]
    print(f"{city}: {geo}/{total} have coordinates")
conn.close()