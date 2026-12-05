"""
hotel_scraper.py - collect the hotels of ONE city from the MakeMyTrip listing page into SQLite.

Why it works this way
  The listing page already contains the data of every hotel (name, price, rating, star
  category, area, sometimes coordinates) as JSON text hidden inside the page. Reading that
  JSON is more reliable than reading the page layout, and we never have to open each hotel page.

Steps (one function each)
  1. main()                     open the listing page and scroll a little
  2. read_hotels_from_html()    find the hotel JSON inside the page
     on_response()              (also keep hotels that arrive in later downloads while scrolling)
  3. make_row()                 pick the fields we need and check them
  4. save_hotel()               store the row in the SQLite file travel.db

Before running, create a file called .env in this folder with:
    LISTING_URL="the MakeMyTrip listing URL of the city"
Run it with:   python scraper.py
"""
import os
import re
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright
from dotenv import load_dotenv

load_dotenv()


# ---------------------------------
# 1. SETTINGS
# ---------------------------------

# Change STATE and CITY (and LISTING_URL in .env) when you scrape another city.
STATE = "Rajasthan"
CITY = "Jaipur"

# The listing URL is read from the .env file
LISTING_URL = os.getenv("LISTING_URL")

import pathlib as _pl
DB_NAME = str(_pl.Path(__file__).resolve().parents[1] / "database" / "travel.db")   # the one database

MAX_HOTELS = 20

INDIA = (6.0, 38.0, 68.0, 98.0)      # lat_min, lat_max, lon_min, lon_max (to reject wrong coordinates)


def dates_from_url(url):
    """MakeMyTrip puts the stay dates in the URL as MMDDYYYY (checkin=11282026).
    Return them as YYYY-MM-DD, so every hotel remembers which dates its price is for."""
    dates = []
    for key in ("checkin", "checkout"):
        match = re.search(key + r"=(\d{2})(\d{2})(\d{4})", url)
        dates.append(f"{match.group(3)}-{match.group(1)}-{match.group(2)}" if match else None)
    return dates


CHECKIN, CHECKOUT = dates_from_url(LISTING_URL or "")


# ---------------------------------
# 2. DATABASE TABLE
# ---------------------------------

COLUMNS = [
    "mmt_id", "name", "city", "state", "checkin", "checkout",
    "property_type", "star_rating",
    "price_per_night", "price_before_discount", "taxes",
    "rating", "rating_text", "rating_count", "review_count",
    "location_rating", "facilities_rating", "food_rating", "cleanliness_rating", "value_rating",
    "area", "landmark", "categories",
    "latitude", "longitude", "coords_source",
    "url", "scraped_at",
]

conn = sqlite3.connect(DB_NAME)

conn.execute("""
CREATE TABLE IF NOT EXISTS hotels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mmt_id TEXT NOT NULL,            -- MakeMyTrip's own hotel id
    name TEXT NOT NULL,
    city TEXT,
    state TEXT,
    checkin TEXT,                    -- the stay dates the price belongs to
    checkout TEXT,
    property_type TEXT,
    star_rating INTEGER,
    price_per_night REAL,            -- per night, before taxes (the price shown on the page)
    price_before_discount REAL,      -- the struck-through price
    taxes REAL,
    rating REAL,
    rating_text TEXT,
    rating_count INTEGER,
    review_count INTEGER,
    location_rating REAL,
    facilities_rating REAL,
    food_rating REAL,
    cleanliness_rating REAL,
    value_rating REAL,
    area TEXT,                       -- e.g. Sindhi Camp
    landmark TEXT,                   -- e.g. 1.5 km drive to Jaipur Railway Station
    categories TEXT,                 -- JSON list, e.g. ["Couple Friendly"]
    latitude REAL,
    longitude REAL,
    coords_source TEXT,              -- where the coordinates came from
    url TEXT,
    scraped_at TEXT,
    UNIQUE (mmt_id, checkin)
)
""")

conn.commit()


# ---------------------------------
# 3. SMALL HELPERS
# ---------------------------------

def to_number(value):
    """'₹4,500' -> 4500.0,  '4.2/5' -> 4.2,  anything that is not a number -> None"""
    match = re.search(r"\d[\d,]*\.?\d*", str(value))
    if not match:
        return None
    return float(match.group().replace(",", ""))


def in_range(value, low, high):
    """Return value if it is between low and high, otherwise None."""
    if value is not None and low <= value <= high:
        return value
    return None


def scroll_down(page, times):
    """Scroll down a few times, so more hotels load."""
    for _ in range(times):
        page.mouse.wheel(0, 3500)
        page.wait_for_timeout(1300)


# ---------------------------------
# 4. FINDING THE HOTELS IN THE PAGE
# ---------------------------------

def find_hotel_dicts(data, found):
    """Walk through any JSON data and collect every part that looks like a hotel."""
    if isinstance(data, dict):
        if "detailDeeplinkUrl" in data and "name" in data:
            found.append(data)                      # this is a hotel
        else:
            for value in data.values():
                find_hotel_dicts(value, found)
    elif isinstance(data, list):
        for item in data:
            find_hotel_dicts(item, found)


def read_hotels_from_html(html):
    """The page keeps its data in <script> tags written as self.__next_f.push([1,"..."]).
    We join those pieces; every line of the result that mentions hotels is plain JSON."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', html)

    text = ""
    for chunk in chunks:
        try:
            text += json.loads('"' + chunk + '"')    # undo the string escaping
        except ValueError:
            continue

    found = []
    for line in text.split("\n"):
        if "detailDeeplinkUrl" not in line:
            continue
        try:
            find_hotel_dicts(json.loads(line[line.index(":") + 1:]), found)
        except ValueError:
            continue
    return found


captured = []      # hotels that arrived in downloads made while the page was scrolling


def on_response(response):
    """Called for every download the page makes. If it is JSON with hotels inside, keep them."""
    try:
        if "json" in response.headers.get("content-type", ""):
            find_hotel_dicts(response.json(), captured)
    except Exception:
        pass            # not every download can be read - that is fine


def hotel_key(hotel):
    return str(hotel.get("id") or hotel.get("name"))


# ---------------------------------
# 5. PICK AND CHECK THE FIELDS
# ---------------------------------

def make_row(hotel):
    """Turn one hotel dict into a flat row. Bad values become None; a hotel needs a name and an id."""
    name = str(hotel.get("name") or "").strip()
    mmt_id = str(hotel.get("id") or "").strip()
    if not name or not mmt_id:
        return None

    price = hotel.get("priceDetail") or {}
    review = hotel.get("reviewSummary") or {}
    place = hotel.get("geoLocation") or {}
    where = hotel.get("locationPersuasion") or []

    # sub-ratings come as a list like [{"displayText": "Cleanliness", "value": 4.1}, ...]
    sub = {}
    for item in review.get("hotelRatingSummary") or []:
        if isinstance(item, dict):
            sub[item.get("displayText")] = to_number(item.get("value"))

    star = in_range(to_number(hotel.get("starRating")), 1, 5)
    rating = in_range(to_number(review.get("cumulativeRating")), 0.1, 5)
    rating_count = to_number(review.get("totalRatingCount"))
    review_count = to_number(review.get("totalReviewCount"))
    price_now = to_number(price.get("displayPrice"))
    price_old = to_number(price.get("price"))
    taxes = to_number(price.get("totalTaxWithFees"))

    lat = in_range(to_number(place.get("latitude")), INDIA[0], INDIA[1])
    lon = in_range(to_number(place.get("longitude")), INDIA[2], INDIA[3])
    if lat is None or lon is None:
        lat = lon = None

    categories = hotel.get("categories")
    categories = [c for c in categories if isinstance(c, str)] if isinstance(categories, list) else []

    return {
        "mmt_id": mmt_id,
        "name": name,
        "city": CITY,
        "state": STATE,
        "checkin": CHECKIN,
        "checkout": CHECKOUT,
        "property_type": hotel.get("propertyType"),
        "star_rating": int(star) if star else None,
        "price_per_night": price_now if price_now and price_now > 0 else None,
        "price_before_discount": price_old if price_old and price_old > 0 else None,
        "taxes": taxes if taxes is not None and taxes >= 0 else None,
        "rating": rating,
        "rating_text": review.get("ratingText"),
        "rating_count": int(rating_count) if rating_count is not None else None,
        "review_count": int(review_count) if review_count is not None else None,
        "location_rating": in_range(sub.get("Location"), 0, 5),
        "facilities_rating": in_range(sub.get("Facilities"), 0, 5),
        "food_rating": in_range(sub.get("Food"), 0, 5),
        "cleanliness_rating": in_range(sub.get("Cleanliness"), 0, 5),
        "value_rating": in_range(sub.get("Value For Money"), 0, 5),
        "area": str(where[0]).strip() or None if len(where) > 0 else None,
        "landmark": str(where[1]).strip() or None if len(where) > 1 else None,
        "categories": json.dumps(categories),
        "latitude": lat,
        "longitude": lon,
        "coords_source": "makemytrip" if lat is not None else None,
        "url": hotel.get("seoUrl") or hotel.get("detailDeeplinkUrl"),
        "scraped_at": datetime.now().isoformat(),
    }


# ---------------------------------
# 6. SAVE
# ---------------------------------

def save_hotel(row):
    sql = (f"INSERT INTO hotels ({', '.join(COLUMNS)}) "
           f"VALUES ({', '.join(':' + c for c in COLUMNS)})")
    try:
        conn.execute(sql, row)
        conn.commit()
        print(f"Saved: {row['name']} | Rs {row['price_per_night']} | rating {row['rating']} "
              f"({row['rating_count']}) | {row['area']} | coordinates: "
              f"{'yes' if row['latitude'] is not None else 'no'}")
    except sqlite3.IntegrityError:
        conn.rollback()
        print("Already saved:", row["name"])


# ---------------------------------
# 7. MAIN SCRAPING PROCESS
# ---------------------------------

def main():

    if not LISTING_URL:
        print("Please put LISTING_URL in the .env file.")
        return

    with sync_playwright() as p:

        browser = p.chromium.launch(headless=False)

        page = browser.new_page()

        page.on("response", on_response)

        print(f"Opening {CITY} hotel listing...")

        page.goto(LISTING_URL, wait_until="domcontentloaded")

        page.wait_for_timeout(5000)

        input("If a login box or popup is showing, click its X to close it "
              "(do NOT close the Chrome window itself). Then press Enter here... ")

        if page.is_closed():
            print("The browser window was closed. Run the script again and leave the window open.")
            return

        page_text = page.locator("body").inner_text().lower()

        if "captcha" in page_text or "access denied" in page_text:
            print("Access restriction detected. Stopping.")
            browser.close()
            return

        # wait (up to 30 seconds) until the first hotel card is really on the page
        try:
            page.wait_for_selector("[data-testid='hotel-card-shell']", timeout=30000)
        except Exception:
            print("No hotel card appeared within 30 seconds.")

        scroll_down(page, 6)

        html = page.content()
        html_hotels = read_hotels_from_html(html)

        # page order first, then anything that arrived later while scrolling
        hotels = {}
        for hotel in html_hotels + captured:
            hotels.setdefault(hotel_key(hotel), hotel)

        print(f"Hotels found: {len(hotels)} ({len(html_hotels)} in the page, "
              f"{len(hotels) - len(html_hotels)} more from later downloads)")

        if not hotels:
            Path("listing_debug.html").write_text(html, encoding="utf-8")
            print("DEBUG: page size =", len(html), "characters")
            print("DEBUG: 'detailDeeplinkUrl' appears", html.count("detailDeeplinkUrl"), "times")
            print("DEBUG: 'hotel-card-shell' appears", html.count("hotel-card-shell"), "times")
            print("DEBUG: saved the page as listing_debug.html")
            print("Send me the lines starting with DEBUG, and attach listing_debug.html.")

        browser.close()

    for hotel in list(hotels.values())[:MAX_HOTELS]:
        row = make_row(hotel)
        if row is None:
            print("Skipped a hotel without a name or id.")
            continue
        save_hotel(row)

    total = conn.execute("SELECT COUNT(*) FROM hotels").fetchone()[0]
    no_coords = conn.execute(
        "SELECT COUNT(*) FROM hotels WHERE latitude IS NULL").fetchone()[0]

    print("Scraping completed!")
    print("Total hotels in travel.db:", total)
    print("Hotels without coordinates:", no_coords, "(run geocode_hotels.py to fill them)")


# ---------------------------------
# 8. RUN PROGRAM
# ---------------------------------

if __name__ == "__main__":
    main()