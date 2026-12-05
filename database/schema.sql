-- database/schema.sql : tables the APP needs (the travel data tables already exist in travel.db).
-- Safe to run many times (IF NOT EXISTS).  Apply with:  python database/init_db.py

CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- one row per trip request; the generated plan is stored as JSON text so "modify day 2" can reload it
CREATE TABLE IF NOT EXISTS trips (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    destination     TEXT NOT NULL,
    days            INTEGER NOT NULL,
    travellers      INTEGER NOT NULL,
    budget_inr      REAL,
    travel_style    TEXT,                 -- e.g. Friends
    interests       TEXT,                 -- JSON list, e.g. ["Heritage","Food"]
    preferences     TEXT,                 -- JSON list, e.g. ["Avoid crowded places"]
    itinerary_json  TEXT,                 -- the latest itinerary (JSON)
    budget_json     TEXT,                 -- the latest budget breakdown (JSON)
    status          TEXT NOT NULL DEFAULT 'draft',   -- draft / final
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- chat log of a trip (what the user asked, what the agent answered)
CREATE TABLE IF NOT EXISTS history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id     INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'tool')),
    message     TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_history_trip ON history(trip_id, id);

-- what the agent remembers about a user ("I like photography")  -> used by agent/memory.py
CREATE TABLE IF NOT EXISTS user_preferences (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    pref_key    TEXT NOT NULL,            -- e.g. interest, avoid, hotel_style
    pref_value  TEXT NOT NULL,            -- e.g. photography
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, pref_key, pref_value)
);

-- the HISTORY of each tourist place (scraped from Wikipedia by data_collection/history_scraper.py)
CREATE TABLE IF NOT EXISTS place_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    attraction_id   INTEGER NOT NULL UNIQUE REFERENCES attractions(id) ON DELETE CASCADE,
    city            TEXT NOT NULL,
    name            TEXT NOT NULL,
    wikipedia_title TEXT,
    summary         TEXT,                 -- intro of the Wikipedia page
    history         TEXT,                 -- its 'History' section (NULL when the page has none)
    source_url      TEXT,
    license         TEXT,
    match_score     REAL,                 -- how well the page title matches the place name (check low scores by hand)
    fetched_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Names used in the project plan, as read-only views over the real tables
DROP VIEW IF EXISTS places;
CREATE VIEW places AS
    SELECT id, city, name, category, address AS location, hours AS timing,
           entry_fee_inr AS entry_fee, visit_hours AS duration, description, latitude, longitude, popularity
    FROM attractions
    WHERE category = 'see' AND COALESCE(is_active, 1) = 1 AND COALESCE(coords_source, '') != 'parent_place';

DROP VIEW IF EXISTS activities;
CREATE VIEW activities AS
    SELECT id, city, name AS activity, category, entry_fee_inr AS cost,
           visit_hours AS duration, description, latitude, longitude
    FROM attractions
    WHERE category = 'do' AND COALESCE(is_active, 1) = 1;
