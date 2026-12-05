"""
enrich_attractions.py - add three things the day planner needs to every place in travel.db:

  visit_hours      how long a visit takes (hours)
  popularity       'popular' or 'offbeat' (per city)
  entry_fee_inr    entry fee in rupees for an Indian visitor (0 = free, NULL = unknown)

All three are HEURISTICS (simple rules), not facts from a website. Every row keeps the reason:
  duration_source  'wikivoyage' (the page says "2 hours") or 'rule:<word>' (guessed from the name)
Run after wikivoyage_scraper.py and geocode_attractions.py:   python enrich_attractions.py
Safe to run again: it recomputes only its own columns.
"""
import math
import re
import sqlite3

import pathlib as _pl
DB_NAME = str(_pl.Path(__file__).resolve().parents[1] / "database" / "travel.db")   # the one database

# (word found in the name, hours) - the first match wins, so put specific words first
DURATION_RULES = [
    ("clock tower", 0.5), ("ghanta ghar", 0.5), ("gate", 0.5), ("pol", 0.5), ("chowk", 0.5),
    ("show", 1.5), ("dance", 1.5), ("puppet", 1.0), ("festival", 3.0),
    ("dunes", 3.0), ("safari", 3.0), ("desert", 3.0), ("trek", 3.0), ("bicycle", 2.5), ("cycle", 2.5),
    ("ropeway", 1.0),
    ("fort", 3.0), ("palace", 2.0), ("complex", 2.5),
    ("museum", 1.5), ("gallery", 1.0),
    ("temple", 0.75), ("mandir", 0.75), ("masjid", 0.5), ("mosque", 0.5), ("gurudwara", 0.5),
    ("lake", 1.0), ("sagar", 1.0), ("talab", 1.0), ("ghat", 1.0), ("garden", 1.0), ("bagh", 1.0), ("park", 1.5),
    ("haveli", 1.0), ("mahal", 1.0), ("cenotaph", 1.0), ("chhatri", 1.0), ("thada", 1.0), ("step well", 1.0),
    ("baori", 1.0), ("bazaar", 1.5), ("market", 1.5), ("chowk", 1.0),
]
DEFAULT_HOURS = {"see": 1.5, "do": 2.0, "eat": 1.0}
PART_WORDS = ("mahal", "vilas", "chowk", "bhawan", "bhavan", "hall", "diwan", "durbar", "darbar", "zenana")
NOT_A_SIGHT = ("circle", "resort", "hotel", "lodge", "restaurant", "observatory")   # rarely what a visitor calls famous
POPULAR_WORDS = ("unesco", "world heritage", "famous", "largest", "must", "iconic", "most", "popular",
                 "oldest", "landmark", "best", "magnificent", "stunning", "spectacular", "highlight")


def conn_with_columns():
    conn = sqlite3.connect(DB_NAME)
    have = [r[1] for r in conn.execute("PRAGMA table_info(attractions)")]
    for column, kind in [("wikidata", "TEXT"), ("meal_price_inr", "REAL"), ("visit_hours", "REAL"), ("duration_source", "TEXT"),
                         ("popularity", "TEXT"), ("entry_fee_inr", "REAL")]:
        if column not in have:
            conn.execute(f"ALTER TABLE attractions ADD COLUMN {column} {kind}")
    conn.commit()
    return conn


def duration(name, description, category, coords_source):
    """Return (hours, reason)."""
    text = f"{name} {description or ''}".lower()
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|–|to)?\s*(\d+(?:\.\d+)?)?\s*hours?", text)
    if match:                                                   # the page itself says how long
        low = float(match.group(1))
        high = float(match.group(2)) if match.group(2) else low
        hours = (low + high) / 2
        if 0.25 <= hours <= 8:
            return hours, "wikivoyage"
    if coords_source == "parent_place" and any(w in name.lower() for w in PART_WORDS):
        return 0.5, "rule:part of a bigger complex"           # rooms inside a palace: short stop
    lowered = name.lower()
    for word, hours in DURATION_RULES:
        if re.search(r"\b" + re.escape(word) + r"(?:s|es)?\b", lowered):   # whole word: "Pol" yes, "Polo" no
            return hours, f"rule:{word}"
    return DEFAULT_HOURS.get(category, 1.5), "rule:default"


def entry_fee(price):
    """'Indians Rs 50; foreigners Rs 300' -> 50.  'Free' -> 0.  Nothing readable -> None."""
    if not price:
        return None
    text = price.lower()
    amounts = []
    for a in re.findall(r"(?:rs\.?|inr|₹)\s*(\d[\d,]*(?:\.\d+)?)", text):    # must start with a digit
        try:
            amounts.append(float(a.replace(",", "")))
        except ValueError:
            pass
    if amounts:
        return min(amounts)                                    # the lowest = the Indian price
    if "free" in text or "no charge" in text:
        return 0.0
    return None


def popularity_score(name, description, price, hours, wikidata):
    text = (description or "").lower()
    score = math.log1p(len(text)) + 1.5 * sum(word in text for word in POPULAR_WORDS)
    score += 4.0 if wikidata else 0.0                          # has a Wikidata record = a notable place
    head = f"{name} {text[:90]}".lower()
    if any(word in head for word in NOT_A_SIGHT):
        score -= 5.0
    score += 1.0 if price else 0.0                             # staffed, ticketed places are better known
    score += 0.5 if hours else 0.0
    return score


def main():
    conn = conn_with_columns()
    rows = conn.execute("SELECT id, city, category, name, description, price, hours, coords_source, wikidata "
                        "FROM attractions").fetchall()

    scores = {}
    for row_id, city, category, name, description, price, hours, source, wikidata in rows:
        h, reason = duration(name, description, category, source)
        amount = entry_fee(price)
        # the price of a restaurant is a meal, not an entry ticket
        conn.execute("UPDATE attractions SET visit_hours=?, duration_source=?, entry_fee_inr=?, "
                     "meal_price_inr=? WHERE id=?",
                     (h, reason, None if category == "eat" else amount,
                      amount if category == "eat" else None, row_id))
        if category == "see" and source != "parent_place":
            scores.setdefault(city, []).append((popularity_score(name, description, price, hours, wikidata), row_id))

    # popular = the top 40 % of 'see' places in each city; everything else is offbeat
    conn.execute("UPDATE attractions SET popularity='offbeat'")
    for city, items in scores.items():
        items.sort(reverse=True)
        top = items[:max(3, round(len(items) * 0.4))]
        conn.executemany("UPDATE attractions SET popularity='popular' WHERE id=?", [(i,) for _, i in top])
    conn.commit()

    print("POPULAR PLACES PER CITY (check that these are the places you would call famous)")
    for (city,) in conn.execute("SELECT DISTINCT city FROM attractions ORDER BY city"):
        names = [r[0] for r in conn.execute(
            "SELECT name FROM attractions WHERE city=? AND popularity='popular' AND category='see' "
            "ORDER BY page_rank", (city,))]
        print(f"- {city}: {', '.join(names)}")

    print("\nVISIT HOURS: how each value was decided")
    for reason, n in conn.execute("SELECT duration_source, COUNT(*) FROM attractions "
                                  "GROUP BY duration_source ORDER BY 2 DESC LIMIT 12"):
        print(f"- {reason}: {n}")

    print("\nHOW MANY SEE-PLACES HAVE A WIKIDATA ID (the strongest 'famous' signal)")
    for city, total, with_id in conn.execute("SELECT city, COUNT(*), COUNT(wikidata) FROM attractions "
                                             "WHERE category='see' GROUP BY city"):
        print(f"- {city}: {with_id}/{total}")

    print("\nENTRY FEES FOUND (sights and activities only: please check the biggest ones)")
    for city, name, fee in conn.execute("SELECT city, name, entry_fee_inr FROM attractions "
                                        "WHERE entry_fee_inr IS NOT NULL AND entry_fee_inr > 0 "
                                        "ORDER BY entry_fee_inr DESC LIMIT 12"):
        print(f"- {city}: {name}: Rs {fee:.0f}")
    conn.close()


if __name__ == "__main__":
    main()