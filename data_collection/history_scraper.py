"""
history_scraper.py - collect the HISTORY of each tourist place from Wikipedia into travel.db (table place_history).

Wikipedia has an official API, so reading it by program is allowed (we send a User-Agent and wait between requests).
Its text is CC BY-SA 4.0: credit "Wikipedia" in the report and keep source_url (we store both with every row).

For each active sight in attractions:
  1. search Wikipedia for "<place name> <city>"
  2. accept the first hit whose title shares enough words with the place name AND whose text mentions the city
  3. keep the intro (summary) and the "History" section (if the page has one)
Nothing is invented: a place with no good match gets NO row, and is listed at the end so you can fix it by hand.

Run from the project root (needs internet):
    python data_collection/history_scraper.py                 # ALL cities in the database, one after another
    python data_collection/history_scraper.py Jaipur Udaipur  # only the cities you name
    python data_collection/history_scraper.py --retry         # try again the places that had no match
    python data_collection/history_scraper.py --review        # print place -> Wikipedia page, to CHECK the matches
Safe to repeat: raw answers are cached in data/history/raw/, existing rows are not duplicated.
"""
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import HISTORY_DIR  # noqa: E402
from database.connection import get_connection  # noqa: E402

API = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "travel-planner-student-project/1.0 (college project)"
DELAY = 2.0                       # seconds between requests
MIN_OVERLAP = 0.5                 # share of the place-name words that must appear in the page title
SUMMARY_CHARS, HISTORY_CHARS = 700, 1800
SKIP_WORDS = {"the", "of", "aka", "and", "ka", "ki", "ke", "in", "at"}
RAW_DIR = HISTORY_DIR / "raw"

TABLE = """CREATE TABLE IF NOT EXISTS place_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attraction_id INTEGER NOT NULL UNIQUE REFERENCES attractions(id) ON DELETE CASCADE,
    city TEXT NOT NULL, name TEXT NOT NULL, wikipedia_title TEXT, summary TEXT, history TEXT,
    source_url TEXT, license TEXT, match_score REAL, fetched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"""


def api_get(params):
    """One Wikipedia API call, cached on disk by its parameters."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    query = urllib.parse.urlencode({**params, "format": "json"})
    cache = RAW_DIR / (re.sub(r"[^a-z0-9]+", "_", query.lower())[:150] + ".json")
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    request = urllib.request.Request(f"{API}?{query}", headers={"User-Agent": USER_AGENT})
    for attempt in range(4):                                   # HTTP 429 = Wikipedia says "too fast": wait and try again
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                data = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == 3:
                raise
            try:
                wait = int(error.headers.get("Retry-After"))
            except (TypeError, ValueError):
                wait = 30 * (attempt + 1)
            print(f"  (Wikipedia asked us to slow down - waiting {wait} s)")
            time.sleep(wait)
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    time.sleep(DELAY)
    return data


def clean_name(name):
    """'Birla Mandir (aka The Marble Temple)' -> 'Birla Mandir';  'Ambrai @ Amet Haveli' -> 'Ambrai'."""
    return re.split(r"[(@|]", name)[0].strip(" -,;")


def words(text):
    return {w for w in re.findall(r"[a-z]+", text.lower()) if w not in SKIP_WORDS}


def overlap(name, title):
    name_words = words(name)
    return len(name_words & words(title)) / len(name_words) if name_words else 0.0


def split_sections(text):
    """Wikipedia plain text with '== Heading ==' lines -> (intro, {heading: body}) using top-level (==) headings."""
    parts = re.split(r"^==\s*([^=].*?)\s*==\s*$", text, flags=re.M)
    intro, sections = parts[0].strip(), {}
    for heading, body in zip(parts[1::2], parts[2::2]):
        sections[heading.strip()] = re.sub(r"^=+\s*.*?\s*=+\s*$", "", body, flags=re.M).strip()
    return intro, sections


def shorten(text, limit):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("."))
    return cut[:end + 1] if end > limit * 0.5 else cut.rstrip() + "..."


def find_page(name, city):
    """Return (title, intro, history, score) of the best Wikipedia page, or None."""
    hits = api_get({"action": "query", "list": "search", "srsearch": f"{clean_name(name)} {city}",
                    "srlimit": 3})["query"]["search"]
    for hit in hits:
        score = overlap(clean_name(name), hit["title"])
        if score < MIN_OVERLAP:
            continue
        pages = api_get({"action": "query", "prop": "extracts", "explaintext": 1, "exsectionformat": "wiki",
                         "titles": hit["title"], "redirects": 1})["query"]["pages"]
        page = next(iter(pages.values()))
        text = page.get("extract") or ""
        if city.lower() not in text.lower() and "rajasthan" not in text.lower():
            continue                                        # right words, wrong place (another country / city)
        intro, sections = split_sections(text)
        heading = next((h for h in sections if "history" in h.lower()), None)
        return (page["title"], shorten(intro, SUMMARY_CHARS),
                shorten(sections[heading], HISTORY_CHARS) if heading else None, round(score, 2))
    return None


def export_text(conn, city):
    """Write data/history/<city>_history.txt so the RAG pipeline can read it like any other document."""
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    rows = conn.execute("SELECT name, summary, history, source_url FROM place_history "
                        "WHERE city=? AND (history IS NOT NULL OR summary IS NOT NULL) ORDER BY name", (city,)).fetchall()
    blocks = [f"{r['name']} ({city}) - history\n{r['history'] or r['summary']}\nSource: {r['source_url']} (Wikipedia, CC BY-SA 4.0)"
              for r in rows]
    (HISTORY_DIR / f"{city}_history.txt").write_text("\n\n".join(blocks), encoding="utf-8")
    return len(blocks)


def run(cities, retry=False):
    conn = get_connection()
    conn.execute(TABLE)
    for city in cities:
        places = conn.execute(
            "SELECT id, name FROM attractions WHERE city=? AND category='see' AND COALESCE(is_active,1)=1 "
            "AND COALESCE(coords_source,'') != 'parent_place' ORDER BY name", (city,)).fetchall()
        missing = []
        for place in places:
            row = conn.execute("SELECT summary, history FROM place_history WHERE attraction_id=?", (place["id"],)).fetchone()
            if row and (row["summary"] or row["history"] or not retry):
                continue
            try:
                found = find_page(place["name"], city)
            except Exception as error:                      # network problem: keep going, report at the end
                print(f"  ERROR {place['name']}: {error}")
                missing.append(place["name"])
                continue
            if not found:
                conn.execute("INSERT OR IGNORE INTO place_history (attraction_id, city, name) VALUES (?,?,?)",
                             (place["id"], city, place["name"]))
                missing.append(place["name"])
                print(f"  no match: {place['name']}")
                continue
            title, summary, history, score = found
            url = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
            conn.execute("INSERT OR REPLACE INTO place_history (attraction_id, city, name, wikipedia_title, summary, "
                         "history, source_url, license, match_score) VALUES (?,?,?,?,?,?,?,?,?)",
                         (place["id"], city, place["name"], title, summary, history, url, "CC BY-SA 4.0 (Wikipedia)", score))
            print(f"  ok: {place['name']}  ->  {title}  (score {score}{'' if history else ', intro only'})")
            conn.commit()
        conn.commit()
        print(f"{city}: {export_text(conn, city)} places with history text, {len(missing)} without. "
              f"Without: {', '.join(missing) or 'none'}")
    conn.close()


def review(cities):
    conn = get_connection()
    for r in conn.execute("SELECT city, name, wikipedia_title, match_score FROM place_history WHERE city IN (%s) "
                          "ORDER BY city, match_score" % ",".join("?" * len(cities)), cities):
        print(f"{r['city']:10} {r['name'][:35]:35} -> {r['wikipedia_title']}  ({r['match_score']})")
    conn.close()


def all_cities():
    conn = get_connection()
    cities = [r[0] for r in conn.execute("SELECT DISTINCT city FROM attractions WHERE category='see' ORDER BY city")]
    conn.close()
    return cities


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")] or all_cities()
    if "--review" in sys.argv:
        review(args)
    else:
        run(args, retry="--retry" in sys.argv)