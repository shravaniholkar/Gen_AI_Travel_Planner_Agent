"""
wikivoyage_scraper.py - collect city guides and attractions from Wikivoyage into travel.db.

Wikivoyage is a free travel wiki with an official API, so we may read it by program.
Each city page is written in "wikitext" and the places are listed as templates like
    {{see | name=Amber Fort | lat=26.98 | long=75.85 | content=Hill fort ... }}
We keep two things:
  attractions  one row per place (See / Do / Eat), with coordinates when the page has them
  guides       the text sections of the city page (Understand, Get in, Get around ...) - for RAG

Run:   python wikivoyage_scraper.py          (needs internet; takes under a minute)
Safe to run again: raw pages are cached in data/wikivoyage/, rows are not duplicated.
"""
import html
import json
import re
import sqlite3
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import pathlib as _pl
DB_NAME = str(_pl.Path(__file__).resolve().parents[1] / "database" / "travel.db")   # the one database
CACHE = Path(__file__).resolve().parents[1] / "data" / "wikivoyage"
API = "https://en.wikivoyage.org/w/api.php"
USER_AGENT = "travel-planner-student-project/1.0"
DELAY = 2.0
INDIA = (6.0, 38.0, 68.0, 98.0)

CITIES = {                       # state -> cities (the page title on Wikivoyage)
    "Rajasthan": ["Jaipur", "Udaipur", "Jodhpur", "Jaisalmer"],
}
LISTING_TYPES = {"see": "see", "do": "do", "eat": "eat"}        # template name -> category
GUIDE_SECTIONS = {"understand", "get in", "get around", "see", "do", "eat", "drink",
                  "sleep", "stay safe", "buy", "climate", "talk", "go next", "cope"}

conn = sqlite3.connect(DB_NAME)
conn.execute("""
CREATE TABLE IF NOT EXISTS attractions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    state TEXT, city TEXT,
    category TEXT,              -- see / do / eat
    name TEXT NOT NULL,
    description TEXT,
    address TEXT, hours TEXT, price TEXT,
    latitude REAL, longitude REAL,
    wikidata TEXT,              -- Wikidata id (only well-known places have one)
    coords_source TEXT,         -- wikivoyage / osm_name / osm_hotel / parent_place
    page_rank INTEGER,          -- position in the Wikivoyage list (earlier = usually more important)
    source TEXT, scraped_at TEXT,
    UNIQUE (city, category, name)
)""")
for _column in ("coords_source", "wikidata"):                                   # older databases
    if _column not in [r[1] for r in conn.execute("PRAGMA table_info(attractions)")]:
        conn.execute(f"ALTER TABLE attractions ADD COLUMN {_column} TEXT")
conn.execute("""
CREATE TABLE IF NOT EXISTS guides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    state TEXT, city TEXT, section TEXT, text TEXT, source TEXT, scraped_at TEXT,
    UNIQUE (city, section)
)""")
conn.commit()


# ---------------------------------
# 1. DOWNLOAD
# ---------------------------------

def fetch_wikitext(city):
    """Return the wikitext of a city page (from the cache folder if we already have it)."""
    CACHE.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE / f"{city}.txt"
    if cache_file.exists() and cache_file.stat().st_size > 500:
        return cache_file.read_text(encoding="utf-8")

    params = urllib.parse.urlencode({"action": "parse", "page": city, "prop": "wikitext",
                                     "format": "json", "formatversion": 2, "redirects": 1})
    request = urllib.request.Request(f"{API}?{params}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = json.loads(response.read().decode("utf-8"))
    text = (data.get("parse") or {}).get("wikitext") or ""
    if len(text) > 500:
        cache_file.write_text(text, encoding="utf-8")
    time.sleep(DELAY)                      # be polite to the server
    return text


# ---------------------------------
# 2. PARSE WIKITEXT
# ---------------------------------

def clean(text):
    """Remove wiki markup: [[a|b]] -> b, '''bold''', <ref>..</ref>, html tags, small templates."""
    if not text:
        return ""
    text = re.sub(r"<ref[^>]*?/>|<ref[^>]*?>.*?</ref>", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"\{\{\s*(?:INR|Rs|₹)\s*\|\s*([^{}|]*?)\s*\}\}", r"Rs \1", text, flags=re.I)  # prices
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)                       # leftover small templates
    text = re.sub(r"\[\[(?:File|Image|Category):[^\]]*\]\]", "", text, flags=re.I)
    text = re.sub(r"\[\[([^\]|]*)\|([^\]]*)\]\]", r"\2", text)
    text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", text)       # [url label] -> label
    text = re.sub(r"\[https?://[^\]\s]*\]", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("'''", "").replace("''", "")
    text = html.unescape(text).replace("\xa0", " ")                 # &nbsp; &amp; ...
    return re.sub(r"\s+", " ", text).strip()


def find_templates(text):
    """Yield (name, body) for every {{...}} template; handles templates inside templates."""
    i = 0
    while True:
        start = text.find("{{", i)
        if start == -1:
            return
        depth, j = 0, start
        while j < len(text) - 1:
            pair = text[j:j + 2]
            if pair == "{{":
                depth += 1
                j += 2
            elif pair == "}}":
                depth -= 1
                j += 2
                if depth == 0:
                    break
            else:
                j += 1
        body = text[start + 2:j - 2]
        yield body.split("|", 1)[0].strip().lower(), body
        i = j


def split_fields(body):
    """'see | name=A | content=B [[x|y]]' -> {'name': 'A', 'content': 'B [[x|y]]'}"""
    parts, depth, current = [], 0, ""
    k = 0
    while k < len(body):
        two = body[k:k + 2]
        if two in ("{{", "[["):
            depth += 1
            current += two
            k += 2
        elif two in ("}}", "]]"):
            depth -= 1
            current += two
            k += 2
        elif body[k] == "|" and depth == 0:
            parts.append(current)
            current = ""
            k += 1
        else:
            current += body[k]
            k += 1
    parts.append(current)

    fields = {}
    for part in parts[1:]:
        if "=" in part:
            key, value = part.split("=", 1)
            fields[key.strip().lower()] = value.strip()
    return fields


def to_coord(value, low, high):
    try:
        number = float(str(value).strip())
    except ValueError:
        return None
    return number if low <= number <= high else None


def parse_attractions(wikitext):
    """Return a list of dicts, one per See / Do / Eat listing that has a name."""
    places, seen = [], set()
    for name, body in find_templates(wikitext):
        if name not in LISTING_TYPES:
            continue
        fields = split_fields(body)
        title = clean(fields.get("name", ""))
        if not title:
            continue
        category = LISTING_TYPES[name]
        if (category, title.lower()) in seen:
            continue
        seen.add((category, title.lower()))
        lat = to_coord(fields.get("lat"), INDIA[0], INDIA[1])
        lon = to_coord(fields.get("long") or fields.get("lon"), INDIA[2], INDIA[3])
        if lat is None or lon is None:
            lat = lon = None
        places.append({
            "category": category, "name": title,
            "description": clean(fields.get("content") or fields.get("description") or ""),
            "address": clean(fields.get("address", "")) or None,
            "hours": clean(fields.get("hours", "")) or None,
            "price": clean(fields.get("price", "")) or None,
            "latitude": lat, "longitude": lon,
            "wikidata": (re.search(r"Q\d+", fields.get("wikidata", "")) or [None])[0],
        })
    return places


def remove_listings(text):
    """Cut the {{see}}, {{do}}, {{eat}}, {{sleep}} ... templates out of a section (they are saved separately)."""
    for name, body in list(find_templates(text)):
        if name in ("see", "do", "eat", "drink", "sleep", "buy", "listing"):
            text = text.replace("{{" + body + "}}", " ", 1)
    return text


def parse_guides(wikitext):
    """Split the page at its == headings; keep the sections useful for a traveller."""
    pieces = re.split(r"^(={2,3})\s*([^=\n]+?)\s*\1\s*$", wikitext, flags=re.M)
    # pieces = [intro, '==', 'Title', text, '==', 'Title', text, ...]
    sections = {"overview": clean(pieces[0])}
    for n in range(1, len(pieces) - 2, 3):
        title = pieces[n + 1].strip()
        if title.lower() in GUIDE_SECTIONS:
            text = clean(remove_listings(pieces[n + 2]))
            if len(text) > 40:
                sections[title.lower()] = sections.get(title.lower(), "") + " " + text
    return {k: v.strip() for k, v in sections.items() if len(v.strip()) > 40}


# ---------------------------------
# 3. SAVE
# ---------------------------------

def save_city(state, city, wikitext):
    now = datetime.now().isoformat()
    source = f"https://en.wikivoyage.org/wiki/{city}"
    new_places = 0
    for rank, place in enumerate(parse_attractions(wikitext), start=1):
        cur = conn.execute(
            "INSERT INTO attractions (state, city, category, name, description, address, hours, "
            "price, latitude, longitude, coords_source, wikidata, page_rank, source, scraped_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(city, category, name) DO UPDATE SET description=excluded.description, "
            "address=excluded.address, hours=excluded.hours, price=excluded.price, "
            "page_rank=excluded.page_rank, wikidata=excluded.wikidata, "
            "latitude=COALESCE(attractions.latitude, excluded.latitude), "
            "longitude=COALESCE(attractions.longitude, excluded.longitude), "
            "coords_source=COALESCE(attractions.coords_source, excluded.coords_source)",
            (state, city, place["category"], place["name"], place["description"], place["address"],
             place["hours"], place["price"], place["latitude"], place["longitude"],
             "wikivoyage" if place["latitude"] is not None else None, place["wikidata"], rank, source, now))
        new_places += cur.rowcount
    sections = parse_guides(wikitext)
    for section, text in sections.items():
        conn.execute("INSERT OR REPLACE INTO guides (state, city, section, text, source, scraped_at) "
                     "VALUES (?,?,?,?,?,?)", (state, city, section, text, source, now))
    conn.commit()
    return new_places, len(sections)


def main():
    for state, cities in CITIES.items():
        for city in cities:
            try:
                wikitext = fetch_wikitext(city)
            except Exception as error:
                print(f"{city}: download failed ({error})")
                continue
            if not wikitext:
                print(f"{city}: empty page")
                continue
            places, sections = save_city(state, city, wikitext)
            print(f"{city}: {places} places saved or refreshed, {sections} guide sections")

    print("\nATTRACTIONS PER CITY (with coordinates)")
    for city, category, total, with_coords in conn.execute(
            "SELECT city, category, COUNT(*), COUNT(latitude) FROM attractions GROUP BY city, category"):
        print(f"- {city} / {category}: {total} ({with_coords} with coordinates)")


if __name__ == "__main__":
    main()