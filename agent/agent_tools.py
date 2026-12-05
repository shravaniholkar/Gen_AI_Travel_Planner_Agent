"""
agent_tools.py - the tools the Gemini agent can call. Each tool is a thin wrapper around code we already tested.

The LLM reads the name and the docstring of each tool to decide when to call it, so the docstrings are
written for the LLM. All numbers (prices, distances, budgets) come from these tools, never from the LLM.

make_tools(state, user_id) returns the list of tools. `state` remembers the latest plan so the agent can
show or change it; user_id is the id of the user in the users table (preferences are saved with it).
"""
import json
from typing import List, Optional

from langchain_core.tools import tool

from agent import city_planner, itinerary_builder, rag
from agent import tools as t
from database import queries


def make_tools(state, user_id):

    @tool
    def plan_trip(days: int, interests: Optional[List[str]] = None, pace: str = "normal", start_city: str = "",
                  only_cities: Optional[List[str]] = None, exclude_places: Optional[List[str]] = None, travellers: int = 2,
                  budget_inr: int = 0, hotel_level: str = "mid", vegetarian: bool = False) -> str:
        """Create a complete day-by-day trip plan. The code chooses the cities, the order, the days per city,
        the places, hotels, meals and a budget. Call this whenever the user asks for a trip or asks to CHANGE
        a trip (call it again with the changed values; to change pace, interests, days, budget, skip a place,
        or restrict cities). Arguments:
        days = total trip days; interests = any of heritage, nature, spiritual, shopping, photography, culture,
        adventure (or free words); pace = relaxed | normal | packed; start_city = optional first city;
        only_cities = optional list of cities to use; exclude_places = names of places to skip;
        travellers = number of people; budget_inr = total budget in rupees (0 if not given);
        hotel_level = budget | mid | luxury; vegetarian = true if the group is vegetarian."""
        plan = city_planner.plan_trip(days, interests or None, pace=pace, cities=only_cities or None,
                                      start_city=start_city or None, exclude=exclude_places or None)
        if not plan:
            return "No plan could be made: the cities or days given do not leave enough time. Try more days or other cities."
        itinerary = itinerary_builder.build_itinerary(
            plan, travellers=travellers, budget=budget_inr or None, pace=pace,
            hotel_preference=hotel_level, veg=vegetarian)
        state["last_plan"], state["last_itinerary"] = plan, itinerary
        state["last_args"] = {"days": days, "interests": interests, "pace": pace, "start_city": start_city,
                              "only_cities": only_cities, "exclude_places": exclude_places,
                              "travellers": travellers, "budget_inr": budget_inr,
                              "hotel_level": hotel_level, "vegetarian": vegetarian}
        return itinerary_builder.format_itinerary(itinerary)

    @tool
    def show_current_plan() -> str:
        """Return the trip plan made most recently and the settings used for it. Use it when the user asks
        about 'the plan', 'day 2', 'the hotel' etc. before changing anything."""
        if not state.get("last_itinerary"):
            return "There is no plan yet. Ask for the number of days and interests, then call plan_trip."
        return (json.dumps(state["last_args"]) + "\n\n" +
                itinerary_builder.format_itinerary(state["last_itinerary"]))

    @tool
    def search_places(city: str, interests: Optional[List[str]] = None, popular_only: bool = False, limit: int = 6) -> str:
        """List sights and activities of one city, best match for the interests first. Use it for questions
        like 'what is there to see in Jodhpur?' or 'offbeat places in Udaipur' (popular_only=false)."""
        rows = t.search_places(city, interests or None, popularity="popular" if popular_only else None, limit=limit)
        return json.dumps([{k: r[k] for k in ("name", "visit_hours", "entry_fee_inr", "popularity", "description")}
                           for r in rows]) if rows else f"No places found for {city}."

    @tool
    def search_hotels(city: str, max_price_per_night: int = 0, min_stars: int = 0, limit: int = 5) -> str:
        """Find hotels in a city. Each result says whether its price is an estimate (price_is_estimate=true
        means no live price exists: say 'estimated price' to the user)."""
        rows = t.search_hotels(city, max_price=max_price_per_night or None, min_stars=min_stars or None,
                               near=t.city_centre(city), limit=limit)
        return json.dumps([{k: r[k] for k in ("name", "star_rating", "price_per_night", "rating", "area",
                                              "price_is_estimate")} for r in rows]) if rows else f"No hotels found in {city}."

    @tool
    def search_restaurants(city: str, cuisine: str = "", vegetarian: bool = False, pure_vegetarian_only: bool = False,
                           limit: int = 5) -> str:
        """Find restaurants in a city. vegetarian=true returns places that serve vegetarian food (use this for
        'vegetarian restaurants'). pure_vegetarian_only=true returns only places tagged pure vegetarian, which are
        few; use it only if the user asks for pure veg. Bars and snack stalls are left out."""
        veg = "only" if pure_vegetarian_only else ("options" if vegetarian else None)
        rows = t.search_restaurants(city, cuisine=cuisine or None, veg=veg, near=t.city_centre(city), limit=40)
        rows = [r for r in rows if itinerary_builder.is_real_meal(r)][:limit]
        return json.dumps([{"name": itinerary_builder.clean_name(r["name"]), "cuisine": itinerary_builder.short_cuisine(r["cuisine"]),
                            "opening_hours": r["opening_hours"], "veg_info": r["veg_info"]} for r in rows]) \
            if rows else f"No matching restaurants found in {city}."

    @tool
    def city_distance(city_a: str, city_b: str) -> str:
        """Estimated road distance and travel time between two cities."""
        result = t.city_distance(city_a, city_b)
        return json.dumps(result) if result else "Unknown city."

    @tool
    def search_travel_guide(question: str, city: str = "") -> str:
        """Search the travel guides (best season, weather, safety, how to get there, getting around, local
        tips, HISTORY of cities and places) and return passages WITH their source. Use it for any knowledge question and
        quote only what the passages say. If nothing relevant comes back, say the guide has no information."""
        hits = rag.search_knowledge(question, city=city or None, k=4)
        if not hits:
            return "The guide has no information on this."
        return "\n\n".join(f"[{h['city']} / {h['section']} / source: {h['source']}]\n{h['text'][:700]}" for h in hits)

    @tool
    def remember_preference(key: str, value: str) -> str:
        """Save something the user told you about themselves for later: e.g. key='interest', value='photography';
        key='diet', value='vegetarian'; key='hotel_style', value='budget'; key='avoid', value='crowded places'.
        One fact per call.
        Call it whenever the user states a lasting preference."""
        queries.set_preference(user_id, key, value)
        return f"Saved: {key} = {value}"

    return [plan_trip, show_current_plan, search_places, search_hotels, search_restaurants,
            city_distance, search_travel_guide, remember_preference]