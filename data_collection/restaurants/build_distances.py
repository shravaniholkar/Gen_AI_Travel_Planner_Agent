import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))   # relative files (restaurants.db, jaipur.html) live next to this script
import math
import sqlite3
from datetime import datetime, timezone

DB_PATH = "restaurants.db"      
ROAD_FACTOR = 1.25             
AVG_SPEED_KMH = 60            


CITIES = {
    "Jaipur":    (26.9124, 75.7873),
    "Udaipur":   (24.5854, 73.7125),
    "Jodhpur":   (26.2389, 73.0243),
    "Jaisalmer": (26.9157, 70.9083),
}


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


conn = sqlite3.connect(DB_PATH)
conn.execute("""
    CREATE TABLE IF NOT EXISTS city_distances (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        from_city     TEXT NOT NULL,
        to_city       TEXT NOT NULL,
        straight_km   REAL,
        road_km_est   REAL,
        drive_hours_est REAL,
        source        TEXT NOT NULL,
        computed_at   TEXT,
        UNIQUE(from_city, to_city)
    )
""")

now = datetime.now(timezone.utc).isoformat(timespec="seconds")
source = f"Computed: haversine x {ROAD_FACTOR} road factor, {AVG_SPEED_KMH} km/h"

for a, (lat1, lon1) in CITIES.items():
    for b, (lat2, lon2) in CITIES.items():
        if a == b:
            continue                      
        straight = haversine_km(lat1, lon1, lat2, lon2)
        road = straight * ROAD_FACTOR
        hours = road / AVG_SPEED_KMH
        conn.execute("""
            INSERT OR REPLACE INTO city_distances
            (from_city, to_city, straight_km, road_km_est, drive_hours_est, source, computed_at)
            VALUES (?,?,?,?,?,?,?)""",
            (a, b, round(straight, 1), round(road, 1), round(hours, 1), source, now))

conn.commit()

print(f"{'FROM':<10} {'TO':<10} {'straight':>9} {'road est':>9} {'hours':>6}")
for row in conn.execute("""SELECT from_city, to_city, straight_km, road_km_est, drive_hours_est
                           FROM city_distances ORDER BY from_city, to_city"""):
    print(f"{row[0]:<10} {row[1]:<10} {row[2]:>9} {row[3]:>9} {row[4]:>6}")
conn.close()