"""
travel_tools.py - the tools the travel agent can call. Plain Python over travel.db, no AI inside.

Why plain functions?  The agent (an LLM) only DECIDES which tool to call; the numbers
(prices, distances, budgets) always come from the database or from simple maths, so they are
checkable and never made up.

Tools
  search_places(city, interests, popularity, limit)      sights and activities, best match first
  search_hotels(city, max_price, min_stars, near, limit)  hotels (real or estimated prices)
  search_restaurants(city, cuisine, veg, near, limit, include_bars, max_meal_price)   (veg = 'only' or 'options')
  city_distance(city_a, city_b)                           distance and travel time between two cities (estimate)
  nearby_places(lat, lon, city, radius_km)                places close to a point
  estimate_budget(...)                                    day-wise cost of a trip
  get_guide(city, topic)                                  text from the city guide (Wikivoyage)
"""
import math
import statistics

from database.connection import get_connection   # one database for the whole project (see config.py)

ROAD_FACTOR = 1.25           # assumption: roads are about 25 % longer than a straight line (compare with Google Maps)
AVG_SPEED_KMH = 55           # average speed between cities incl. a short break (an assumption; highways are faster, small roads slower)

# interest -> words that signal it in a place's name or description
INTEREST_WORDS = {
    "heritage":    ["fort", "palace", "haveli", "museum", "mahal", "cenotaph", "unesco", "historic", "baori", "stepwell"],
    "nature":      ["lake", "garden", "park", "dunes", "desert", "hill", "wildlife", "sanctuary", "bagh"],
    "spiritual":   ["temple", "mandir", "ghat", "gurudwara", "masjid", "dargah", "shrine"],
    "shopping":    ["market", "bazaar", "bazar", "shop", "handicraft", "emporium"],
    "photography": ["view", "sunset", "sunrise", "lake", "fort", "dunes", "panoramic", "ghat", "haveli"],
    "culture":     ["show", "dance", "folk", "museum", "puppet", "festival", "art"],
    "adventure":   ["safari", "trek", "camel", "cycle", "bicycle", "zip", "ropeway", "jeep"],
}


def connect():
    return get_connection()


def km(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


def city_centre(city, conn=None):
    """The middle of a city = median position of its sights."""
    conn = conn or connect()
    rows = conn.execute("SELECT latitude, longitude FROM attractions WHERE city=? AND category='see' "
                        "AND latitude IS NOT NULL AND coords_source IN ('wikivoyage','osm_name') AND COALESCE(is_active,1) = 1", (city,)).fetchall()
    if not rows:
        return None
    return statistics.median(r[0] for r in rows), statistics.median(r[1] for r in rows)


# ---------------------------------
# PLACES
# ---------------------------------

def interest_score(row, interests):
    text = f"{row['name']} {row['description'] or ''}".lower()
    score = 0.0
    for interest in interests or []:
        words = INTEREST_WORDS.get(interest.lower(), [interest.lower()])
        score += sum(1 for w in words if w in text)
    return score


def search_places(city, interests=None, popularity=None, category="see", limit=10):
    """Best places for the given interests. Only places with coordinates, parts of a bigger complex excluded."""
    conn = connect()
    sql = ("SELECT name, category, description, latitude, longitude, visit_hours, entry_fee_inr, popularity, "
           "hours AS opening_hours FROM attractions WHERE city=? AND latitude IS NOT NULL "
           "AND COALESCE(coords_source,'') != 'parent_place' AND COALESCE(is_active,1) = 1")
    args = [city]
    if category in ("see", "do", "eat"):
        sql += " AND category=?"
        args.append(category)
    if popularity in ("popular", "offbeat"):
        sql += " AND popularity=?"
        args.append(popularity)
    rows = conn.execute(sql, args).fetchall()
    ranked = sorted(rows, key=lambda r: (interest_score(r, interests), r["popularity"] == "popular"), reverse=True)
    result = [dict(r) for r in ranked[:limit]]
    for item in result:
        item["description"] = (item["description"] or "")[:300]
    return result


def nearby_places(lat, lon, city, radius_km=3.0, limit=8):
    conn = connect()
    rows = conn.execute("SELECT name, category, latitude, longitude, visit_hours, popularity FROM attractions "
                        "WHERE city=? AND latitude IS NOT NULL AND category IN ('see','do') "
                        "AND COALESCE(coords_source,'') != 'parent_place' AND COALESCE(is_active,1) = 1", (city,)).fetchall()
    close = [(km(lat, lon, r["latitude"], r["longitude"]), r) for r in rows]
    close = sorted([(d, r) for d, r in close if d <= radius_km], key=lambda x: x[0])[:limit]
    return [{**dict(r), "distance_km": round(d, 1)} for d, r in close]


# ---------------------------------
# HOTELS AND FOOD
# ---------------------------------

def search_hotels(city, max_price=None, min_stars=None, near=None, limit=5):
    """Hotels cheapest-good first. 'near' = (lat, lon) of where the day starts. Says if a price is an estimate."""
    conn = connect()
    sql = ("SELECT name, star_rating, price_per_night, rating, rating_count, area, property_type, "
           "latitude, longitude, COALESCE(price_source, 'makemytrip') AS price_source FROM hotels WHERE city=?")
    args = [city]
    if max_price:
        sql += " AND price_per_night <= ?"
        args.append(max_price)
    if min_stars:
        sql += " AND star_rating >= ?"
        args.append(min_stars)
    rows = [dict(r) for r in conn.execute(sql, args)]
    for r in rows:
        r["distance_km"] = (round(km(near[0], near[1], r["latitude"], r["longitude"]), 1)
                            if near and r["latitude"] is not None else None)
        r["price_is_estimate"] = r["price_source"] != "makemytrip"
    # real ratings (when we have them) first, then closeness to the centre, then price
    rows.sort(key=lambda r: (-(r["rating"] or 0), r["distance_km"] if r["distance_km"] is not None else 99,
                             r["price_per_night"] or 0))
    return rows[:limit]


def search_restaurants(city, cuisine=None, veg=None, near=None, limit=5, include_bars=False, max_meal_price=None):
    """Places to eat, nearest first.
       veg='only'          -> pure vegetarian places (OpenStreetMap tag diet:vegetarian=only)
       veg='options'       -> places that have vegetarian dishes (tag yes or only); NOT necessarily pure veg
       include_bars        -> bars / lounges are left out unless True
       max_meal_price      -> rupees per person for a main meal; places with an unknown price are kept
       Each result has price_note (text from Wikivoyage), meal_price_inr (estimate, may be None), price_tier."""
    conn = connect()
    rows = [dict(r) for r in conn.execute(
        "SELECT name, kind, category, cuisine, opening_hours, area, veg_info, price_note, meal_price_inr, price_tier, "
        "description, latitude, longitude FROM restaurants WHERE city=? AND COALESCE(is_active,1) = 1", (city,))]
    out = []
    for r in rows:
        if r["category"] == "drink" and not include_bars:
            continue
        if not any(ch.isascii() and ch.isalpha() for ch in r["name"] or ""):
            continue                                   # name only in Devanagari etc.: unreadable in the plan
        if cuisine and cuisine.lower() not in (r["cuisine"] or "").lower():
            continue
        if veg == "only" and r["veg_info"] != "only":
            continue
        if veg == "options" and r["veg_info"] not in ("yes", "only"):
            continue
        if max_meal_price and r["meal_price_inr"] is not None and r["meal_price_inr"] > max_meal_price:
            continue
        has_position = near and r["latitude"] is not None and r["longitude"] is not None
        r["distance_km"] = round(km(near[0], near[1], r["latitude"], r["longitude"]), 1) if has_position else None
        out.append(r)
    out.sort(key=lambda r: (r["distance_km"] if r["distance_km"] is not None else 99, r["name"]))
    return out[:limit]


# ---------------------------------
# DISTANCES, BUDGET, GUIDE
# ---------------------------------

def city_distance(city_a, city_b):
    """Straight-line distance x road factor, and time at an average speed. An ESTIMATE, labelled as one."""
    conn = connect()
    a, b = city_centre(city_a, conn), city_centre(city_b, conn)
    if not a or not b:
        return None
    straight = km(a[0], a[1], b[0], b[1])
    road = straight * ROAD_FACTOR
    return {"from": city_a, "to": city_b, "road_km": round(road), "hours": round(road / AVG_SPEED_KMH, 1),
            "note": "estimate from coordinates, not a live route"}


def estimate_budget(days, travellers, hotel_price_per_night, entry_fees_per_person=0.0,
                    meals_per_person_per_day=700.0, local_transport_per_day=800.0, intercity_km=0.0,
                    rooms=None):
    """Simple, explainable budget in rupees. Rooms: 2 people share one room unless told otherwise."""
    rooms = rooms or math.ceil(travellers / 2)
    nights = max(days - 1, 0)
    parts = {
        "hotel": hotel_price_per_night * nights * rooms,
        "food": meals_per_person_per_day * travellers * days,
        "entry_tickets": entry_fees_per_person * travellers,
        "local_transport": local_transport_per_day * days,
        "intercity_travel": round(intercity_km * 12),         # shared taxi, about Rs 12 per km for the group
    }
    parts["total"] = sum(parts.values())
    parts["assumptions"] = (f"{rooms} room(s), {nights} night(s), meals Rs {meals_per_person_per_day:.0f} per "
                            "person per day, taxi Rs 12/km for the group")
    return parts


# a topic can be written with several words in the guide text
TOPIC_WORDS = {
    "climate":   ["climate", "weather", "temperature", "summer", "winter", "monsoon", "rain", "season"],
    "transport": ["bus", "train", "taxi", "auto", "rickshaw", "airport", "railway", "get around"],
    "safety":    ["safe", "scam", "avoid", "police", "caution", "crime"],
    "food":      ["eat", "food", "restaurant", "thali", "street food", "cuisine"],
    "shopping":  ["shop", "market", "bazaar", "buy", "handicraft"],
}


def get_guide(city, topic=None):
    """Guide text from the database. (The RAG version searches by meaning; this one looks up by section
    name and, if no section has that name, returns the passages that mention the word.)"""
    conn = connect()
    if not topic:
        return [dict(r) for r in conn.execute("SELECT section, text FROM guides WHERE city=?", (city,))]
    topic = topic.lower()
    rows = conn.execute("SELECT section, text FROM guides WHERE city=? AND section LIKE ?",
                        (city, f"%{topic}%")).fetchall()
    if rows:
        return [dict(r) for r in rows]
    words = TOPIC_WORDS.get(topic, [topic])
    found = []
    for r in conn.execute("SELECT section, text FROM guides WHERE city=?", (city,)):
        lowered = r["text"].lower()
        positions = [lowered.find(w) for w in words if lowered.find(w) != -1]
        if positions:                                          # a passage around the first mention
            position = min(positions)
            start = max(0, position - 150)
            found.append({"section": r["section"], "text": "..." + r["text"][start:position + 350] + "..."})
    return found


# ---------------------------------
# PLACE HISTORY (scraped from Wikipedia by data_collection/history_scraper.py)
# ---------------------------------

def get_place_history(city, name, max_chars=None):
    """History of one place: {"name", "history", "source_url"} or None when we have no text for it.
    Uses the 'History' section, or the page intro when the page has no such section."""
    conn = connect()
    try:
        row = conn.execute("SELECT name, summary, history, source_url FROM place_history WHERE city=? "
                           "AND lower(name)=lower(?)", (city, name)).fetchone()
    except Exception:                                      # table not created yet: run python database/init_db.py
        return None
    text = (row["history"] or row["summary"]) if row else None
    if not text:
        return None
    if max_chars and len(text) > max_chars:
        cut = text[:max_chars]
        text = cut[:cut.rfind(". ") + 1] if ". " in cut else cut.rstrip() + "..."
    return {"name": row["name"], "history": text, "source_url": row["source_url"]}