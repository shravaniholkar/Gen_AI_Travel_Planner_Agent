"""
osm_scraper.py - collect HOTELS and RESTAURANTS around each city from OpenStreetMap (Overpass API).

OpenStreetMap is open data with an official API, so reading it by program is allowed (we keep the
requests few and polite). It gives names, coordinates and sometimes stars, cuisine and opening hours.
It does NOT give prices or reviews, so:
  * hotel prices are ESTIMATED from the star category and marked  price_source = 'estimate_by_stars'
  * restaurants have no rating (we do not invent one)

Where is "the city"?  We search a circle around the middle of the city's tourist places
(the average position of the attractions already in travel.db).

Run (after wikivoyage_scraper.py, so the city centres exist):   python osm_scraper.py
Safe to run again: raw answers are cached in data/osm/ and rows are not duplicated.
"""
import json
import sqlite3
import statistics
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import pathlib as _pl
DB_NAME = str(_pl.Path(__file__).resolve().parents[1] / "database" / "travel.db")   # the one database
CACHE = Path(__file__).resolve().parents[1] / "data" / "osm"
OVERPASS = "https://overpass-api.de/api/interpreter"
USER_AGENT = "travel-planner-student-project/1.0"
DELAY = 8.0                                  # seconds between requests (Overpass asks for politeness)
INDIA = (6.0, 38.0, 68.0, 98.0)
CHECKIN, CHECKOUT = "2026-11-28", "2026-11-29"      # same stay dates as the MakeMyTrip hotels

CITIES = {"Rajasthan": ["Jaipur", "Udaipur", "Jodhpur", "Jaisalmer"]}
RADIUS_M = {"Jaipur": 8000, "Udaipur": 6000, "Jodhpur": 6000, "Jaisalmer": 4000}
FALLBACK_CENTRE = {"Jaipur": (26.9124, 75.7873), "Udaipur": (24.5854, 73.7125),
                   "Jodhpur": (26.2389, 73.0243), "Jaisalmer": (26.9157, 70.9083)}
MAX_HOTELS, MAX_RESTAURANTS = 25, 30

# rough price of one night for 2 people, in rupees, by star category (an ESTIMATE, not a quote)
STAR_PRICE = {1: 900, 2: 1800, 3: 3200, 4: 6500, 5: 12000}
TYPE_PRICE = {"hostel": 700, "guest_house": 1800, "motel": 1800, "hotel": 3000, "resort": 6000}

conn = sqlite3.connect(DB_NAME)
hotel_columns = [r[1] for r in conn.execute("PRAGMA table_info(hotels)")]
if not hotel_columns:
    raise SystemExit("There is no hotels table in travel.db yet. Run scraper.py once (Jaipur) first, "
                     "or copy the scraper's CREATE TABLE here.")
if "price_source" not in hotel_columns:
    conn.execute("ALTER TABLE hotels ADD COLUMN price_source TEXT")
conn.execute("""
CREATE TABLE IF NOT EXISTS restaurants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    osm_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL, state TEXT, city TEXT,
    kind TEXT,                    -- restaurant / cafe / fast_food
    cuisine TEXT, opening_hours TEXT, website TEXT, phone TEXT, area TEXT,
    veg_info TEXT,                -- diet:vegetarian tag if present (yes / only / no)
    latitude REAL, longitude REAL,
    source TEXT, scraped_at TEXT
)""")
conn.commit()


# ---------------------------------
# 1. WHERE IS THE CITY
# ---------------------------------

def city_centre(city):
    rows = conn.execute("SELECT latitude, longitude FROM attractions WHERE city=? AND category='see' "
                        "AND latitude IS NOT NULL AND coords_source IN ('wikivoyage','osm_name')",
                        (city,)).fetchall() if table_exists("attractions") else []
    if len(rows) >= 3:
        return (statistics.median(r[0] for r in rows), statistics.median(r[1] for r in rows))
    return FALLBACK_CENTRE[city]


def table_exists(name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


# ---------------------------------
# 2. DOWNLOAD
# ---------------------------------

def overpass(kind, city, query):
    CACHE.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE / f"{city}_{kind}.json"
    if cache_file.exists() and cache_file.stat().st_size > 50:
        return json.loads(cache_file.read_text(encoding="utf-8"))
    body = urllib.parse.urlencode({"data": query}).encode()
    request = urllib.request.Request(OVERPASS, data=body, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = json.loads(response.read().decode("utf-8"))
    cache_file.write_text(json.dumps(data), encoding="utf-8")
    time.sleep(DELAY)
    return data


def query_for(tag_filter, lat, lon, radius):
    return (f'[out:json][timeout:90];(nwr{tag_filter}(around:{radius},{lat},{lon}););out center tags 400;')


# ---------------------------------
# 3. TURN ELEMENTS INTO ROWS
# ---------------------------------

def position(element):
    lat = element.get("lat") or (element.get("center") or {}).get("lat")
    lon = element.get("lon") or (element.get("center") or {}).get("lon")
    if lat is None or lon is None:
        return None, None
    if INDIA[0] <= lat <= INDIA[1] and INDIA[2] <= lon <= INDIA[3]:
        return float(lat), float(lon)
    return None, None


def stars_of(tags):
    try:
        value = int(float(str(tags.get("stars", "")).replace("S", "").strip()))
        return value if 1 <= value <= 5 else None
    except ValueError:
        return None


def hotel_row(element, state, city):
    tags = element.get("tags") or {}
    name = (tags.get("name") or "").strip()
    lat, lon = position(element)
    if not name or lat is None:
        return None
    kind = tags.get("tourism", "hotel")
    stars = stars_of(tags)
    price = STAR_PRICE[stars] if stars else TYPE_PRICE.get(kind, 2500)
    return {
        "mmt_id": f"osm_{element['type']}_{element['id']}", "name": name, "city": city, "state": state,
        "checkin": CHECKIN, "checkout": CHECKOUT, "property_type": kind, "star_rating": stars,
        "price_per_night": float(price), "price_before_discount": None, "taxes": None,
        "rating": None, "rating_text": None, "rating_count": None, "review_count": None,
        "location_rating": None, "facilities_rating": None, "food_rating": None,
        "cleanliness_rating": None, "value_rating": None,
        "area": tags.get("addr:suburb") or tags.get("addr:neighbourhood") or tags.get("addr:street"),
        "landmark": None, "categories": json.dumps([]),
        "latitude": lat, "longitude": lon, "coords_source": "osm",
        "url": tags.get("website") or tags.get("contact:website"),
        "scraped_at": datetime.now().isoformat(), "price_source": "estimate_by_stars",
    }


def completeness(element):
    """Better-described places first: stars, website, phone, opening hours, cuisine."""
    tags = element.get("tags") or {}
    return sum(key in tags for key in ("stars", "website", "contact:website", "phone", "contact:phone",
                                       "opening_hours", "cuisine", "addr:street"))


def save_hotels(elements, state, city):
    elements = sorted((e for e in elements if (e.get("tags") or {}).get("name")),
                      key=completeness, reverse=True)[:MAX_HOTELS]
    saved = 0
    for element in elements:
        row = hotel_row(element, state, city)
        if not row:
            continue
        columns = [c for c in row if c in hotel_columns or c == "price_source"]
        sql = (f"INSERT OR IGNORE INTO hotels ({', '.join(columns)}) "
               f"VALUES ({', '.join(':' + c for c in columns)})")
        saved += conn.execute(sql, row).rowcount
    conn.commit()
    return saved


def save_restaurants(elements, state, city):
    elements = sorted((e for e in elements if (e.get("tags") or {}).get("name")),
                      key=completeness, reverse=True)[:MAX_RESTAURANTS]
    saved = 0
    for element in elements:
        tags = element["tags"]
        lat, lon = position(element)
        if lat is None:
            continue
        saved += conn.execute(
            "INSERT OR IGNORE INTO restaurants (osm_id, name, state, city, kind, cuisine, opening_hours, "
            "website, phone, area, veg_info, latitude, longitude, source, scraped_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"{element['type']}_{element['id']}", tags["name"].strip(), state, city, tags.get("amenity"),
             tags.get("cuisine"), tags.get("opening_hours"), tags.get("website") or tags.get("contact:website"),
             tags.get("phone") or tags.get("contact:phone"),
             tags.get("addr:suburb") or tags.get("addr:street"), tags.get("diet:vegetarian"),
             lat, lon, "openstreetmap", datetime.now().isoformat())).rowcount
    conn.commit()
    return saved


def main():
    for state, cities in CITIES.items():
        for city in cities:
            lat, lon = city_centre(city)
            radius = RADIUS_M[city]
            print(f"\n=== {city} (centre {lat:.4f}, {lon:.4f}, radius {radius} m) ===")
            try:
                real = conn.execute("SELECT COUNT(*) FROM hotels WHERE city=? AND price_source IS NULL "
                                    "AND mmt_id NOT LIKE 'osm_%'", (city,)).fetchone()[0]
                if real >= 8:                                  # real MakeMyTrip hotels already exist
                    print(f"  {real} real hotels already saved, skipping OpenStreetMap hotels")
                    hotels = {"elements": []}
                else:
                    hotels = overpass("hotels", city, query_for('["tourism"~"^(hotel|guest_house|hostel|resort|motel)$"]',
                                                                lat, lon, radius))
                food = overpass("food", city, query_for('["amenity"~"^(restaurant|cafe|fast_food)$"]',
                                                        lat, lon, radius))
            except Exception as error:
                print(f"  download failed: {error}")
                continue
            print(f"  hotels saved: {save_hotels(hotels.get('elements', []), state, city)} "
                  f"(of {len(hotels.get('elements', []))} found)")
            print(f"  restaurants saved: {save_restaurants(food.get('elements', []), state, city)} "
                  f"(of {len(food.get('elements', []))} found)")

    print("\nHOTELS PER CITY AND PRICE SOURCE")
    for city, source, n in conn.execute("SELECT city, COALESCE(price_source, 'makemytrip'), COUNT(*) "
                                        "FROM hotels GROUP BY city, 2"):
        print(f"- {city}: {n} ({source})")
    print("RESTAURANTS PER CITY")
    for city, n in conn.execute("SELECT city, COUNT(*) FROM restaurants GROUP BY city"):
        print(f"- {city}: {n}")


if __name__ == "__main__":
    main()