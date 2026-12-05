"""
check_all.py - one report on the whole database: is the data complete and sensible?
Run:   python check_all.py
"""
import math
import pathlib
import sqlite3
import statistics

conn = sqlite3.connect(str(pathlib.Path(__file__).resolve().parents[1] / "database" / "travel.db"))
tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]


def km(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


print("ROWS PER TABLE AND CITY")
for table in ("hotels", "attractions", "restaurants", "guides"):
    if table in tables:
        for city, n in conn.execute(f"SELECT city, COUNT(*) FROM {table} GROUP BY city"):
            print(f"- {table} | {city}: {n}")
    else:
        print(f"- {table}: TABLE MISSING")

# the centre of each city = the middle of its tourist places
centres = {}
for (city,) in conn.execute("SELECT DISTINCT city FROM attractions"):
    rows = conn.execute("SELECT latitude, longitude FROM attractions WHERE city=? AND category='see' "
                        "AND coords_source IN ('wikivoyage','osm_name')", (city,)).fetchall()
    if rows:
        centres[city] = (statistics.median(r[0] for r in rows), statistics.median(r[1] for r in rows))

print("\nPLACES FAR FROM THEIR CITY CENTRE (over 30 km: wrong match, or a day trip?)")
far = 0
for table in ("hotels", "attractions", "restaurants"):
    if table not in tables:
        continue
    for name, city, lat, lon in conn.execute(f"SELECT name, city, latitude, longitude FROM {table} "
                                             "WHERE latitude IS NOT NULL"):
        if city in centres and km(lat, lon, *centres[city]) > 30:
            far += 1
            print(f"- {table} | {city} | {name} | {km(lat, lon, *centres[city]):.0f} km")
print(f"({far} found)")

print("\nMISSING VALUES: hotels (no coordinates / no price)")
for city, no_coords, no_price, total in conn.execute(
        "SELECT city, SUM(latitude IS NULL), SUM(price_per_night IS NULL), COUNT(*) FROM hotels GROUP BY city"):
    print(f"- {city}: {no_coords}/{total} without coordinates, {no_price}/{total} without price")

print("\nDUPLICATE NAMES INSIDE A CITY")
dupes = 0
for table in ("hotels", "restaurants"):
    for city, name, n in conn.execute(f"SELECT city, lower(name), COUNT(*) FROM {table} "
                                      "GROUP BY city, lower(name) HAVING COUNT(*) > 1"):
        dupes += 1
        print(f"- {table} | {city} | {name} x{n}")
print(f"({dupes} found)")

print("\nHOTEL PRICES PER NIGHT (min / median / max) AND WHERE THE PRICE COMES FROM")
for city, source, low, high, n in conn.execute(
        "SELECT city, COALESCE(price_source, 'makemytrip'), MIN(price_per_night), MAX(price_per_night), COUNT(*) "
        "FROM hotels GROUP BY city, 2"):
    prices = [r[0] for r in conn.execute("SELECT price_per_night FROM hotels WHERE city=? AND "
                                         "COALESCE(price_source,'makemytrip')=? AND price_per_night IS NOT NULL",
                                         (city, source))]
    median = statistics.median(prices) if prices else None
    print(f"- {city} | {source} | {n} hotels | {low} / {median} / {high}")

print("\nGUIDE TEXT FOR RAG")
for city, n, chars in conn.execute("SELECT city, COUNT(*), SUM(length(text)) FROM guides GROUP BY city"):
    print(f"- {city}: {n} sections, {chars} characters")
conn.close()