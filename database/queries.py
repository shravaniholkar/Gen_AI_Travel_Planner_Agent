"""
database/queries.py - every database function the agent (Person 1) and the Streamlit app (Person 3) need.

    from database import queries as q

TRAVEL DATA (read only; thin wrappers over agent/tools.py so there is one implementation)
    get_places(city, interests, category, popularity, limit)
    get_activities(city, interests, limit)
    get_hotels(city, max_price, min_stars, near, limit)
    get_restaurants(city, cuisine, veg, near, limit, include_bars, max_meal_price)
    calculate_budget(days, travellers, hotel_price_per_night, budget_inr, ...)
    get_place_history(city, name)                 -> history of a place (scraped from Wikipedia) or None

APP DATA (users, trips, chat history, remembered preferences)
    get_or_create_user(name)                      -> {"id", "name"}
    save_trip(user_id, destination, days, travellers, budget_inr, ...)   -> trip_id
    update_trip(trip_id, itinerary, budget, status)
    get_trip(trip_id) / list_trips(user_id) / delete_trip(trip_id) / delete_user(user_id)
    add_message(trip_id, role, message) / get_history(trip_id, limit)
    set_preference(user_id, key, value) / get_preferences(user_id) / remove_preference(user_id, key, value)

Lists and dicts (interests, itinerary, budget) are stored as JSON text and come back as Python objects.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import tools  # noqa: E402
from database.connection import get_connection  # noqa: E402


# ------------------------------------------------------------------ travel data
def get_places(city, interests=None, category="see", popularity=None, limit=10):
    """Sights ('see') or activities ('do'), best match for the interests first. Junk rows are already hidden."""
    return tools.search_places(city, interests, popularity=popularity, category=category, limit=limit)


def get_activities(city, interests=None, limit=10):
    return tools.search_places(city, interests, category="do", limit=limit)


def get_hotels(city, max_price=None, min_stars=None, near=None, limit=5):
    """Each hotel has price_per_night and price_is_estimate (True when the price is not a real listing price)."""
    return tools.search_hotels(city, max_price=max_price, min_stars=min_stars, near=near, limit=limit)


def get_restaurants(city, cuisine=None, veg=None, near=None, limit=5, include_bars=False, max_meal_price=None):
    return tools.search_restaurants(city, cuisine=cuisine, veg=veg, near=near, limit=limit,
                                    include_bars=include_bars, max_meal_price=max_meal_price)


def get_place_history(city, name, max_chars=None):
    """History text of a place (from Wikipedia) or None. {"name", "history", "source_url"}"""
    return tools.get_place_history(city, name, max_chars)


def calculate_budget(days, travellers, hotel_price_per_night, budget_inr=None, **kwargs):
    """Budget in rupees. kwargs go to tools.estimate_budget (entry_fees_per_person, meals_per_person_per_day,
    local_transport_per_day, intercity_km, rooms).
    Returns {"breakdown": {"hotel":..,"food":..,...}, "total", "assumptions"} and, when budget_inr is given,
    also "budget", "within_budget", "remaining". The breakdown is ready for a Plotly pie/bar chart."""
    parts = tools.estimate_budget(days, travellers, hotel_price_per_night, **kwargs)
    result = {"breakdown": {k: v for k, v in parts.items() if k not in ("total", "assumptions")},
              "total": parts["total"], "assumptions": parts["assumptions"]}
    if budget_inr is not None:
        result.update(budget=budget_inr, within_budget=parts["total"] <= budget_inr, remaining=budget_inr - parts["total"])
    return result


# ------------------------------------------------------------------ helpers
def _dump(value):
    return None if value is None else json.dumps(value, ensure_ascii=False, default=str)


def _load(text):
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def _trip(row):
    if row is None:
        return None
    trip = dict(row)
    for key in ("interests", "preferences", "itinerary_json", "budget_json"):
        trip[key] = _load(trip[key])
    trip["itinerary"], trip["budget"] = trip.pop("itinerary_json"), trip.pop("budget_json")
    return trip


def _run(sql, args=(), fetch=None):
    conn = get_connection()
    try:
        cur = conn.execute(sql, args)
        conn.commit()
        if fetch == "one":
            return cur.fetchone()
        if fetch == "all":
            return cur.fetchall()
        return cur.lastrowid
    finally:
        conn.close()


# ------------------------------------------------------------------ users
def get_or_create_user(name):
    name = name.strip()
    _run("INSERT OR IGNORE INTO users (name) VALUES (?)", (name,))
    return dict(_run("SELECT id, name FROM users WHERE name=?", (name,), "one"))


def delete_user(user_id):
    _run("DELETE FROM users WHERE id=?", (user_id,))


# ------------------------------------------------------------------ trips
def save_trip(user_id, destination, days, travellers, budget_inr=None, travel_style=None,
              interests=None, preferences=None, itinerary=None, budget=None):
    return _run("INSERT INTO trips (user_id, destination, days, travellers, budget_inr, travel_style, interests, "
                "preferences, itinerary_json, budget_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (user_id, destination, days, travellers, budget_inr, travel_style, _dump(interests),
                 _dump(preferences), _dump(itinerary), _dump(budget)))


def update_trip(trip_id, itinerary=None, budget=None, status=None):
    """Store a new version of the itinerary/budget (e.g. after 'make it more photography focused')."""
    _run("UPDATE trips SET itinerary_json=COALESCE(?, itinerary_json), budget_json=COALESCE(?, budget_json), "
         "status=COALESCE(?, status), updated_at=CURRENT_TIMESTAMP WHERE id=?",
         (_dump(itinerary), _dump(budget), status, trip_id))


def get_trip(trip_id):
    return _trip(_run("SELECT * FROM trips WHERE id=?", (trip_id,), "one"))


def list_trips(user_id):
    """Newest first; the big itinerary/budget fields are left out (use get_trip for them)."""
    rows = _run("SELECT id, destination, days, travellers, budget_inr, travel_style, status, created_at, updated_at "
                "FROM trips WHERE user_id=? ORDER BY id DESC", (user_id,), "all")
    return [dict(r) for r in rows]


def delete_trip(trip_id):
    _run("DELETE FROM trips WHERE id=?", (trip_id,))


# ------------------------------------------------------------------ chat history
def add_message(trip_id, role, message):
    """role is 'user', 'assistant' or 'tool'."""
    return _run("INSERT INTO history (trip_id, role, message) VALUES (?,?,?)", (trip_id, role, message))


def get_history(trip_id, limit=None):
    """Oldest first. With limit, the LAST `limit` messages (what an agent needs as recent context)."""
    rows = _run("SELECT role, message, created_at FROM history WHERE trip_id=? ORDER BY id", (trip_id,), "all")
    rows = [dict(r) for r in rows]
    return rows[-limit:] if limit else rows


# ------------------------------------------------------------------ memory (preferences the agent remembers)
def set_preference(user_id, key, value):
    """set_preference(1, 'interest', 'photography')  - saving the same fact twice does nothing."""
    _run("INSERT OR IGNORE INTO user_preferences (user_id, pref_key, pref_value) VALUES (?,?,?)",
         (user_id, key.strip().lower(), value.strip().lower()))


def get_preferences(user_id):
    """{'interest': ['photography', 'food'], 'avoid': ['crowded places']}"""
    out = {}
    for r in _run("SELECT pref_key, pref_value FROM user_preferences WHERE user_id=? ORDER BY id", (user_id,), "all"):
        out.setdefault(r["pref_key"], []).append(r["pref_value"])
    return out


def remove_preference(user_id, key, value):
    _run("DELETE FROM user_preferences WHERE user_id=? AND pref_key=? AND pref_value=?",
         (user_id, key.strip().lower(), value.strip().lower()))
