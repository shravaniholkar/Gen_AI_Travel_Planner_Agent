import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))   # relative files (restaurants.db, jaipur.html) live next to this script
import json
import sqlite3
import time
from datetime import datetime, timezone

import requests
from bs4 import BeautifulSoup

from scrape_restaurants import CITIES, HEADERS, DB_PATH


def get_section_items(soup, section_id):
    heading = soup.find("h2", id=section_id)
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


def parse_listing(li, template_name):
    for tag in li.find_all("link"):
        raw = tag.get("data-mw")
        if not raw:
            continue
        data = json.loads(raw)
        for part in data.get("parts", []):
            if isinstance(part, dict) and "template" in part:
                tpl = part["template"]
                if tpl["target"]["wt"].strip().lower() == template_name:
                    return {k: v.get("wt", "").strip() for k, v in tpl["params"].items()}
    return None


conn = sqlite3.connect(DB_PATH)


try:
    conn.execute("ALTER TABLE restaurants ADD COLUMN category TEXT")
except sqlite3.OperationalError:
    pass
conn.execute("UPDATE restaurants SET category='eat' WHERE category IS NULL")
conn.commit()

for city in CITIES:
    url = f"https://en.wikivoyage.org/wiki/{city}"
    resp = requests.get(url, headers=HEADERS, timeout=30)
    if resp.status_code != 200:
        print(f"!! {city}: status {resp.status_code}")
        continue

    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    added = 0

    for li in get_section_items(soup, "Drink"):
        p = parse_listing(li, "drink")
        if p is None or not p.get("name"):
            continue
        try:
            lat, lon = float(p.get("lat")), float(p.get("long"))
            coord_src = "Wikivoyage"
        except (TypeError, ValueError):
            lat, lon, coord_src = None, None, None

        cur = conn.execute("""
            INSERT OR IGNORE INTO restaurants
            (name, city, address, latitude, longitude, phone, hours, price_note,
             description, source, source_url, scraped_at, coord_source, category)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (p["name"], city, p.get("address") or None, lat, lon,
             p.get("phone") or None, p.get("hours") or None, p.get("price") or None,
             p.get("content") or None, "Wikivoyage", url, now, coord_src, "drink"))
        added += cur.rowcount

    conn.commit()
    print(f"{city}: added {added} drink/cafe places")
    time.sleep(2)

print("\n--- TOTALS ---")
for city in CITIES:
    n = conn.execute("SELECT COUNT(*) FROM restaurants WHERE city=?", (city,)).fetchone()[0]
    print(f"{city}: {n} total (target 10+)")
conn.close()