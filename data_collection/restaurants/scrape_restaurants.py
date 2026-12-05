import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))   # relative files (restaurants.db, jaipur.html) live next to this script
import json
import sqlite3
import time
from datetime import datetime, timezone

import requests
from bs4 import BeautifulSoup

CITIES = ["Jaipur", "Udaipur", "Jodhpur", "Jaisalmer"]
HEADERS = {"User-Agent": "rajasthan-travel-project/1.0 (college project)"}
DB_PATH = "restaurants.db"
MIN_TARGET = 10


def get_eat_items(soup):
    """Find the Eat section and return all <li> items inside it."""
    heading = None
    for section_id in ["Eat", "Eat_and_drink", "Eating"]:
        heading = soup.find("h2", id=section_id)
        if heading:
            break
    if heading is None:
        return []

    classes = heading.parent.get("class") or []
    start = heading.parent if "mw-heading" in classes else heading

    items = []
    for sibling in start.find_next_siblings():
        sib_classes = sibling.get("class") or []
        if sibling.name == "h2" or "mw-heading2" in sib_classes:
            break
        items.extend(sibling.find_all("li"))
    return items


def parse_listing(li):
    """Return the template data of one <li>, or None if it isn't a listing."""
    for tag in li.find_all("link"):
        raw = tag.get("data-mw")
        if not raw:
            continue
        data = json.loads(raw)
        for part in data.get("parts", []):
            if isinstance(part, dict) and "template" in part:
                tpl = part["template"]
                if tpl["target"]["wt"].strip().lower() == "eat":
                    return {k: v.get("wt", "").strip() for k, v in tpl["params"].items()}
    return None


def scrape_city(city):
    url = f"https://en.wikivoyage.org/wiki/{city}"
    response = requests.get(url, headers=HEADERS, timeout=30)
    if response.status_code != 200:
        print(f"  !! {city}: page failed (status {response.status_code})")
        return []

    soup = BeautifulSoup(response.text, "html.parser")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []

    for li in get_eat_items(soup):
        p = parse_listing(li)
        if p is None or not p.get("name"):
            continue
        try:
            lat, lon = float(p.get("lat")), float(p.get("long"))
        except (TypeError, ValueError):
            lat, lon = None, None

        rows.append({
            "name": p["name"],
            "city": city,
            "address": p.get("address") or None,
            "latitude": lat,
            "longitude": lon,
            "phone": p.get("phone") or None,
            "hours": p.get("hours") or None,
            "price_note": p.get("price") or None,
            "description": p.get("content") or None,
            "source": "Wikivoyage",
            "source_url": url,
            "scraped_at": now,
        })
    return rows


def save_rows(rows):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS restaurants (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            city        TEXT NOT NULL,
            address     TEXT,
            latitude    REAL,
            longitude   REAL,
            phone       TEXT,
            hours       TEXT,
            price_note  TEXT,
            description TEXT,
            source      TEXT NOT NULL,
            source_url  TEXT,
            scraped_at  TEXT,
            UNIQUE(city, name)
        )
    """)
    conn.executemany("""
        INSERT OR IGNORE INTO restaurants
        (name, city, address, latitude, longitude, phone, hours,
         price_note, description, source, source_url, scraped_at)
        VALUES
        (:name, :city, :address, :latitude, :longitude, :phone, :hours,
         :price_note, :description, :source, :source_url, :scraped_at)
    """, rows)
    conn.commit()
    conn.close()


if __name__ == "__main__":
    for city in CITIES:
        print(f"Scraping {city} ...")
        rows = scrape_city(city)
        save_rows(rows)
        print(f"  found {len(rows)} restaurants")
        time.sleep(2)         


    conn = sqlite3.connect(DB_PATH)
    print("\n--- RESULT vs TARGET (>= %d per city) ---" % MIN_TARGET)
    for city in CITIES:
        total = conn.execute(
            "SELECT COUNT(*) FROM restaurants WHERE city=?", (city,)).fetchone()[0]
        with_geo = conn.execute(
            "SELECT COUNT(*) FROM restaurants WHERE city=? AND latitude IS NOT NULL",
            (city,)).fetchone()[0]
        flag = "OK " if total >= MIN_TARGET else "LOW"
        print(f"[{flag}] {city}: {total} restaurants, {with_geo} with coordinates")
    conn.close()