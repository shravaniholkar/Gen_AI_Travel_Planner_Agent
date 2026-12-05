"""
api/main.py - the FastAPI backend of the AI Travel Planner (India).

Run (from the project folder, virtual environment active):
    uvicorn api.main:app --reload
Swagger UI:  http://127.0.0.1:8000/docs        ReDoc: http://127.0.0.1:8000/redoc

Groups of endpoints
  System       GET  /health, /cities
  Data         GET  /places, /hotels, /restaurants, /distance, /guide, /history     (the scraped SQLite database)
  Planner      POST /plan                      (city_planner + itinerary_builder: plain code, no API key needed)
  AI agent     POST /chat                      (Gemini agent with tools and memory), POST /knowledge/search (RAG)
  Trips        POST/GET/DELETE /trips          (saved in table trips)
  Preferences  GET/POST/DELETE /preferences    (long-term memory, table user_preferences)
"""
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query

from agent import city_planner, itinerary_builder
from agent import tools as t
from api.schemas import (ChatRequest, ChatResponse, KnowledgeRequest, PlanRequest, PreferenceIn, SessionIn,
                         TripCreate)
from database import queries

app = FastAPI(
    title="AI Travel Planner - Rajasthan",
    version="1.0",
    description="Agentic RAG travel planner. Cities, days and places are chosen by code from scraped data "
                "(Wikivoyage, Wikipedia, OpenStreetMap); a Gemini agent with tools, RAG and memory explains "
                "and changes the plan. Prices, distances and visit hours are estimates.",
)

STATES: Dict[str, dict] = {}        # per user: the latest plan (shared by /plan and the chat agent)
AGENTS: Dict[str, object] = {}      # per user: the Gemini agent (created on first /chat)


def state_of(user_name: str) -> dict:
    return STATES.setdefault(user_name, {})


def user_of(user_name: str) -> dict:
    return queries.get_or_create_user(user_name)


def known_city(city: str) -> str:
    """Match a city name ignoring case, or answer 404 with the list of cities we have."""
    cities = {c.lower(): c for c in t_cities()}
    if city.lower() not in cities:
        raise HTTPException(404, f"No data for '{city}'. Available cities: {', '.join(sorted(cities.values()))}")
    return cities[city.lower()]


def t_cities() -> List[str]:
    conn = t.connect()
    rows = [r[0] for r in conn.execute("SELECT DISTINCT city FROM attractions ORDER BY city")]
    conn.close()
    return rows


# ------------------------------------------------------------------ System
@app.get("/health", tags=["System"])
def health():
    """Is the API running, and how much data does the database hold?"""
    conn = t.connect()
    counts = {name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
              for name in ("attractions", "hotels", "restaurants", "guides", "place_history")}
    conn.close()
    return {"status": "ok", "rows": counts}


@app.get("/cities", tags=["System"])
def cities():
    """The cities we have data for."""
    return {"cities": t_cities()}


# ------------------------------------------------------------------ Data (scraped database)
@app.get("/places", tags=["Data"])
def places(city: str, interests: Optional[List[str]] = Query(None), limit: int = Query(10, ge=1, le=200)):
    """Sights in a city, best match for the interests first (for example heritage, photography)."""
    return {"city": known_city(city), "places": t.search_places(known_city(city), interests, limit=limit)}


@app.get("/hotels", tags=["Data"])
def hotels(city: str, max_price: Optional[float] = None, min_stars: Optional[float] = None,
           limit: int = Query(5, ge=1, le=30)):
    """Hotels in a city. Prices are real only for Jaipur (MakeMyTrip); the others are estimated by star category."""
    return {"city": known_city(city), "hotels": t.search_hotels(known_city(city), max_price, min_stars, limit=limit)}


@app.get("/restaurants", tags=["Data"])
def restaurants(city: str, cuisine: Optional[str] = None, vegetarian: bool = False,
                limit: int = Query(5, ge=1, le=30)):
    """Restaurants in a city, optionally by cuisine or with vegetarian options."""
    found = t.search_restaurants(known_city(city), cuisine, "options" if vegetarian else None, limit=limit)
    return {"city": known_city(city), "restaurants": found}


@app.get("/distance", tags=["Data"])
def distance(city_a: str, city_b: str):
    """Estimated road distance and travel time between two cities (from coordinates, not a live route)."""
    return t.city_distance(known_city(city_a), known_city(city_b))


@app.get("/guide", tags=["Data"])
def guide(city: str, topic: Optional[str] = None):
    """Wikivoyage guide text of a city (topics: do, eat, sleep, get in, get around, ...)."""
    return {"city": known_city(city), "guide": t.get_guide(known_city(city), topic)}


@app.get("/history", tags=["Data"])
def history(city: str, name: str, max_chars: int = Query(600, ge=100, le=5000)):
    """Short history of a place (from Wikipedia, CC BY-SA)."""
    found = t.get_place_history(known_city(city), name, max_chars)
    if not found:
        raise HTTPException(404, f"No history stored for '{name}' in {city}.")
    return found


# ------------------------------------------------------------------ Planner
@app.post("/plan", tags=["Planner"])
def plan(request: PlanRequest):
    """Build a day-wise multi-city itinerary (cities, order, day split, meals, hotels, budget).
    The plan is also remembered for the chat agent of the same user_name."""
    chosen = [known_city(c) for c in request.only_cities]
    best = city_planner.plan_trip(request.days, request.interests or None, pace=request.pace,
                                  cities=chosen or None, start_city=request.start_city or None,
                                  exclude=request.exclude_places or None)
    if not best:
        raise HTTPException(422, "No plan fits these settings. Try more days or other cities.")
    itinerary = itinerary_builder.build_itinerary(
        best, travellers=request.travellers, budget=request.budget_inr or None, pace=request.pace,
        hotel_preference=request.hotel_level, veg=request.vegetarian)
    args = request.model_dump(exclude={"user_name"})
    args["only_cities"], args["budget_inr"] = chosen or None, request.budget_inr
    args["vegetarian"], args["exclude_places"] = request.vegetarian, request.exclude_places or None
    state_of(request.user_name).update({"last_plan": best, "last_itinerary": itinerary, "last_args": args})
    return {"itinerary": itinerary, "text": itinerary_builder.format_itinerary(itinerary)}


@app.post("/itinerary/text", tags=["Planner"])
def itinerary_text(itinerary: Dict[str, Any]):
    """Turn an itinerary (as returned by /plan) into plain text, for downloading or printing."""
    try:
        return {"text": itinerary_builder.format_itinerary(itinerary)}
    except (KeyError, TypeError):
        raise HTTPException(422, "This is not an itinerary made by /plan.")


# ------------------------------------------------------------------ AI agent
def agent_of(user_name: str):
    if user_name not in AGENTS:
        from agent.travel_agent import TravelAgent
        try:
            AGENTS[user_name] = TravelAgent(user_name=user_name, state=state_of(user_name))
        except RuntimeError as error:                       # for example: no GOOGLE_API_KEY in .env
            raise HTTPException(503, f"The AI agent is not ready: {error}")
    return AGENTS[user_name]


@app.post("/chat", response_model=ChatResponse, tags=["AI agent"])
def chat(request: ChatRequest):
    """Talk to the Gemini agent. It chooses tools (plan_trip, search_places, search_travel_guide, ...), uses RAG
    for history and guide questions, and remembers preferences. The reply includes the plan if it changed."""
    result = agent_of(request.user_name).chat(request.message)
    if request.trip_id and queries.get_trip(request.trip_id):
        queries.add_message(request.trip_id, "user", request.message)
        queries.add_message(request.trip_id, "assistant", result["reply"])
    return ChatResponse(reply=result["reply"], tools_used=result["tools_used"], itinerary=result["itinerary"],
                        preferences=result["preferences"], plan_settings=state_of(request.user_name).get("last_args"))


@app.put("/session/{user_name}", tags=["AI agent"])
def restore_session(user_name: str, session: SessionIn):
    """Tell the chat agent which plan the user is looking at (for example after opening a saved trip)."""
    args = session.settings or {}
    state_of(user_name).clear()
    state_of(user_name).update({"last_itinerary": session.itinerary, "last_args": args})
    return {"restored": True}


@app.post("/knowledge/search", tags=["AI agent"])
def knowledge_search(request: KnowledgeRequest):
    """RAG only (no LLM): the passages of the vector database closest in meaning to the question."""
    try:
        from agent import rag
        passages = rag.search_knowledge(request.query, city=request.city, k=request.k)
    except Exception as error:                              # the index is not built yet: python -m agent.rag
        raise HTTPException(503, f"The knowledge index is not ready ({error}). Run: python -m agent.rag")
    return {"query": request.query, "passages": passages}


# ------------------------------------------------------------------ Trips
@app.post("/trips", status_code=201, tags=["Trips"])
def create_trip(trip: TripCreate):
    """Save a trip for a user."""
    user = user_of(trip.user_name)
    trip_id = queries.save_trip(user["id"], trip.title, trip.days, trip.travellers, budget_inr=trip.budget_inr,
                                travel_style=trip.travel_style, interests=trip.interests,
                                preferences={"settings": trip.settings}, itinerary=trip.itinerary,
                                budget=trip.itinerary.get("budget"))
    return {"trip_id": trip_id}


@app.get("/trips", tags=["Trips"])
def list_trips(user_name: str = "guest"):
    """The saved trips of a user (without the full itinerary)."""
    return {"trips": [{k: v for k, v in trip.items() if k not in ("itinerary", "budget")}
                      for trip in queries.list_trips(user_of(user_name)["id"])]}


@app.get("/trips/{trip_id}", tags=["Trips"])
def get_trip(trip_id: int):
    """One saved trip with its full itinerary."""
    trip = queries.get_trip(trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found.")
    return trip


@app.delete("/trips/{trip_id}", tags=["Trips"])
def delete_trip(trip_id: int):
    """Delete a saved trip and its chat messages."""
    if not queries.get_trip(trip_id):
        raise HTTPException(404, "Trip not found.")
    queries.delete_trip(trip_id)
    return {"deleted": trip_id}


# ------------------------------------------------------------------ Preferences (long-term memory)
@app.get("/preferences/{user_name}", tags=["Preferences"])
def get_preferences(user_name: str):
    """What the agent remembers about a user."""
    return {"user_name": user_name, "preferences": queries.get_preferences(user_of(user_name)["id"])}


@app.post("/preferences", status_code=201, tags=["Preferences"])
def add_preference(preference: PreferenceIn):
    """Remember one fact, for example diet = vegetarian."""
    queries.set_preference(user_of(preference.user_name)["id"], preference.key, preference.value)
    return {"saved": {preference.key: preference.value}}


@app.delete("/preferences", tags=["Preferences"])
def delete_preference(user_name: str, key: str, value: str):
    """Forget one remembered fact."""
    queries.remove_preference(user_of(user_name)["id"], key, value)
    return {"removed": {key: value}}
