"""
itinerary_builder.py - turn a trip plan (cities, days, places) into a DAY-BY-DAY itinerary with hotels,
meals, travel legs and a budget check.

Input : the result of city_planner.plan_trip(...)
Output: days with timed stops, lunch and dinner suggestions, hotel per city, and a budget

How a day is built
  1. places of a city are split over its days: each day starts with the best unplaced place and then
     adds the nearest places until the day's hours are used (so a day stays in one part of town)
  2. the stops of a day are visited nearest-next, starting with the major sight (cooler morning, fewer crowds)
  3. lunch is inserted around 1 pm, near the stop before it; dinner is suggested near the last stop
  4. the first day in a new city loses hours to the road trip from the previous city
All prices and travel times are estimates; every estimate is listed in "notes".
"""
import math
import re

from agent import tools as t

START_HOUR = {"relaxed": 10.0, "normal": 9.5, "packed": 8.5}     # when the first stop of a day starts
LUNCH_AT = 13.0
LUNCH_HOURS = 1.0
CITY_SPEED_KMH = 20                   # crawling through town traffic, tuk-tuk / taxi
HOTEL_TIERS = {"budget": (0, 2500), "mid": (2500, 7000), "luxury": (7000, 10 ** 7)}
DAY_HOURS = {"relaxed": 5.0, "normal": 7.0, "packed": 9.0}
MAX_MEAL_PRICE = 600                  # rupees per person for one meal: keeps lunch/dinner picks in line with the food budget
EVENING_START = 19.0
EVENING_WORDS = ("show", "dance", "puppet", "sound and light", "light show", "aarti", "folk performance")


def is_evening_event(place):
    return place["category"] == "do" and any(w in place["name"].lower() for w in EVENING_WORDS)


def clean_name(name):
    """OpenStreetMap names can carry ' | Multi cuisine Restro |' and stray punctuation."""
    name = (name or "").split("|")[0].strip(" -,;")
    return name or "restaurant"


def short_cuisine(text, keep=3):
    parts = [w.strip().replace("_", " ") for w in re.split(r"[;,]", text or "") if w.strip()]
    parts = [w for w in parts if w not in ("tea", "coffee")] or parts
    return ", ".join(parts[:keep])


def clock(hour):
    hour = max(hour, 0)
    return f"{int(hour):02d}:{int(round((hour - int(hour)) * 60)) % 60:02d}"


# ---------------------------------
# 1. SPLIT PLACES OVER DAYS
# ---------------------------------

def split_over_days(places, capacities):
    """places: best first. capacities: sightseeing hours of each day. Return a list of lists of places."""
    days = [[] for _ in capacities]
    left = list(capacities)
    todo = list(places)
    for d in range(len(capacities)):
        if not todo:
            break
        seed = next((p for p in todo if (p["visit_hours"] or 1.5) + t_transit() <= left[d]), None)
        if seed is None:
            continue
        current = seed
        while current is not None:
            days[d].append(current)
            left[d] -= (current["visit_hours"] or 1.5) + t_transit()
            todo.remove(current)
            fits = [p for p in todo if (p["visit_hours"] or 1.5) + t_transit() <= left[d]]
            current = min(fits, key=lambda p: t.km(current["latitude"], current["longitude"],
                                                   p["latitude"], p["longitude"]), default=None)
    for p in todo:                                         # anything left goes to the day with most room
        d = max(range(len(left)), key=lambda i: left[i])
        if (p["visit_hours"] or 1.5) + t_transit() <= left[d] + 0.5:
            days[d].append(p)
            left[d] -= (p["visit_hours"] or 1.5) + t_transit()
    return days


def t_transit():
    return 0.4


def order_stops(stops):
    """Major sight first, then always the nearest unvisited stop."""
    if not stops:
        return []
    first = max(stops, key=lambda p: ((p["visit_hours"] or 1.5), p["popularity"] == "popular"))
    route, rest = [first], [p for p in stops if p is not first]
    while rest:
        last = route[-1]
        nxt = min(rest, key=lambda p: t.km(last["latitude"], last["longitude"], p["latitude"], p["longitude"]))
        route.append(nxt)
        rest.remove(nxt)
    return route


# ---------------------------------
# 2. HOTEL AND MEALS
# ---------------------------------

def pick_hotel(city, centre, preference, max_per_night):
    low, high = HOTEL_TIERS.get(preference, HOTEL_TIERS["mid"])
    cap = min(high, max_per_night) if max_per_night else high
    hotels = t.search_hotels(city, max_price=cap, near=centre, limit=40)
    hotels = [h for h in hotels if h["price_per_night"] and h["price_per_night"] >= low] or hotels
    hotels.sort(key=lambda h: (-(h["star_rating"] or 0), h["distance_km"] if h["distance_km"] is not None else 99))
    if not hotels:                                         # nothing under the cap: take the cheapest
        hotels = sorted(t.search_hotels(city, near=centre, limit=40), key=lambda h: h["price_per_night"] or 10 ** 9)
    return hotels[0] if hotels else None


NOT_A_MEAL = re.compile(r"\b(bar|restrobar|pub|lounge|brewery|pani ?puri|tea|chai|snter|chaat|juice|ice ?cream|kulfi|sweets?|bakery)\b", re.I)


def is_real_meal(place):
    """A sit-down place for lunch or dinner: not a bar, a snack stall or fast food."""
    return place.get("kind") != "fast_food" and not NOT_A_MEAL.search(place["name"] or "")


def pick_meal(city, near, veg, used):
    options = t.search_restaurants(city, veg="options" if veg else None, near=near, limit=40,
                                    max_meal_price=MAX_MEAL_PRICE)
    options = [o for o in options if is_real_meal(o)][:8] or options[:8]
    options = [o for o in options if o["name"] not in used] or options
    if options:
        used.add(options[0]["name"])
    return options[0] if options else None


# ---------------------------------
# 3. BUILD
# ---------------------------------

def build_itinerary(plan, travellers=2, budget=None, pace="normal", hotel_preference="mid", veg=False,
                    meals_per_person_per_day=700.0, local_transport_per_day=800.0):
    day_hours = DAY_HOURS.get(pace, 7.0)
    rooms = math.ceil(travellers / 2)
    total_days = sum(plan["days_per_city"])
    nights_total = max(total_days - 1, 0)
    notes = ["Travel times are estimates from coordinates, not live routes.",
             "Entry fees come from Wikivoyage and may be out of date; places without a fee are counted as free."]
    # a hotel budget: about 40 % of the total budget, if the user gave one
    max_hotel_night = (0.4 * budget) / (max(nights_total, 1) * rooms) if budget else None

    days, used_meals, day_number = [], set(), 0
    entry_per_person, hotel_cost, hotels_used = 0.0, 0.0, []
    for index, city in enumerate(plan["cities"]):
        leg_in = plan["legs"][index - 1] if index > 0 else None
        lost = city["hours_on_road_in"]                    # road + check-in, from the planner
        capacities, road_hours, carry = [], [], lost
        for _ in range(city["days"]):
            use = min(carry, day_hours)                    # hours of this day spent on the road / checking in
            capacities.append(day_hours - use)
            road_hours.append(use)
            carry -= use
        buckets = split_over_days(list(city["places"]), capacities)           # the planner's order: best first

        centre = t.city_centre(city["city"])
        hotel = pick_hotel(city["city"], centre, hotel_preference, max_hotel_night)
        nights = city["nights"]
        if hotel:
            hotel_cost += (hotel["price_per_night"] or 0) * nights * rooms
            hotels_used.append({"city": city["city"], "nights": nights, **{k: hotel[k] for k in (
                "name", "star_rating", "price_per_night", "rating", "price_is_estimate", "area")}})
            if hotel["price_is_estimate"]:
                notes.append(f"{city['city']}: hotel price is an estimate by star category (no live price).")

        for d in range(city["days"]):
            day_number += 1
            evening = [p for p in buckets[d] if is_evening_event(p)]          # shows belong in the evening
            stops = order_stops([p for p in buckets[d] if not is_evening_event(p)])
            clock_now = START_HOUR.get(pace, 9.5) + road_hours[d]
            day = {"day": day_number, "city": city["city"], "travel": None, "stops": [], "lunch": None,
                   "dinner": None, "hotel": hotel["name"] if hotel and (day_number < total_days) else None}
            if d == 0 and leg_in:
                day["travel"] = (f"{leg_in['from']} to {leg_in['to']}: about {leg_in['road_km']} km, "
                                 f"{leg_in['hours']} h by road (estimate)")
            day["travel_day"] = road_hours[d] >= 0.6 * day_hours and not stops     # mostly spent on the road
            if not stops and road_hours[d] == 0 and d > 0:
                day["note"] = "free day: rest, shopping or an extra visit"
            lunched, previous = False, None
            for stop in stops:
                if previous:
                    clock_now += 0.15 + t.km(previous["latitude"], previous["longitude"],
                                             stop["latitude"], stop["longitude"]) * t.ROAD_FACTOR / CITY_SPEED_KMH
                if not lunched and clock_now >= LUNCH_AT - 0.5:
                    ref = previous or stop
                    day["lunch"] = pick_meal(city["city"], (ref["latitude"], ref["longitude"]), veg, used_meals)
                    clock_now = max(clock_now, LUNCH_AT) + LUNCH_HOURS
                    lunched = True
                fee = stop["entry_fee_inr"] or 0.0
                entry_per_person += fee
                day["stops"].append({"time": f"{clock(clock_now)}-{clock(clock_now + (stop['visit_hours'] or 1.5))}",
                                     "name": stop["name"], "category": stop["category"],
                                     "hours": stop["visit_hours"], "fee_per_person": fee or None,
                                     "latitude": stop["latitude"], "longitude": stop["longitude"],
                                     "popular": stop["popularity"] == "popular",
                                     "extra_trip_km": stop.get("extra_trip_km") or None,
                                     "history": (t.get_place_history(city["city"], stop["name"], max_chars=350) or {}).get("history")})
                clock_now += stop["visit_hours"] or 1.5
                previous = stop
            if stops and not lunched:                      # a short day: lunch near the last stop
                day["lunch"] = pick_meal(city["city"], (stops[-1]["latitude"], stops[-1]["longitude"]), veg, used_meals)
            for event in evening:
                fee = event["entry_fee_inr"] or 0.0
                entry_per_person += fee
                day["evening"] = {"time": f"{clock(EVENING_START)}-{clock(EVENING_START + (event['visit_hours'] or 1.5))}",
                                  "name": event["name"], "fee_per_person": fee or None}
            if stops:
                day["dinner"] = pick_meal(city["city"], (stops[-1]["latitude"], stops[-1]["longitude"]), veg, used_meals)
            days.append(day)

    intercity_km = sum(l["road_km"] for l in plan["legs"])
    budget_parts = {
        "hotel": round(hotel_cost),
        "food": round(meals_per_person_per_day * travellers * total_days),
        "entry_tickets": round(entry_per_person * travellers),
        "local_transport": round(local_transport_per_day * total_days),
        "intercity_travel": round(intercity_km * 12),
    }
    budget_parts["total"] = sum(budget_parts.values())
    result = {"summary": plan["explanation"], "days": days, "hotels": hotels_used, "budget": budget_parts,
              "budget_assumptions": (f"{rooms} room(s) for {travellers} people; meals Rs {meals_per_person_per_day:.0f} "
                                     f"per person per day; local transport Rs {local_transport_per_day:.0f} per day; "
                                     "inter-city taxi Rs 12 per km for the group"),
              "notes": sorted(set(notes))}
    if budget:
        gap = budget_parts["total"] - budget
        result["budget_check"] = ({"within_budget": True, "left": round(-gap)} if gap <= 0 else
                                  {"within_budget": False, "over_by": round(gap),
                                   "ideas": ["choose the 'budget' hotel tier", "reduce days or cities",
                                             "skip the ticketed places"]})
    return result


def format_itinerary(it):
    lines = [it["summary"], ""]
    for day in it["days"]:
        lines.append(f"DAY {day['day']} - {day['city']}")
        if day["travel"]:
            lines.append(f"  Travel: {day['travel']}" + ("  (travel day: arrive and rest)" if day.get("travel_day") else ""))
        if day.get("note"):
            lines.append(f"  {day['note']}")
        for s in day["stops"]:
            fee = f", Rs {s['fee_per_person']:.0f} per person" if s["fee_per_person"] else ""
            far = f" (day trip, about {s['extra_trip_km']} km out)" if s["extra_trip_km"] else ""
            lines.append(f"  {s['time']}  {s['name']} ({s['hours']} h{fee}){far}")
            if s.get("history"):
                lines.append(f"      History: {s['history']}")
        if day["lunch"]:
            lines.append(f"  Lunch: {clean_name(day['lunch']['name'])} ({short_cuisine(day['lunch'].get('cuisine')) or 'restaurant'})")
        if day["dinner"]:
            lines.append(f"  Dinner: {clean_name(day['dinner']['name'])}")
        if day.get("evening"):
            e = day["evening"]
            lines.append(f"  Evening {e['time']}  {e['name']}" + (f" (Rs {e['fee_per_person']:.0f} per person)" if e["fee_per_person"] else ""))
        if day["hotel"]:
            lines.append(f"  Night at: {day['hotel']}")
        lines.append("")
    lines.append("HOTELS: " + "; ".join(
        f"{h['city']}: {h['name']} Rs {h['price_per_night']:.0f}/night x {h['nights']} night(s)"
        + (" (estimated price)" if h["price_is_estimate"] else "") for h in it["hotels"]))
    b = it["budget"]
    lines.append("BUDGET: " + ", ".join(f"{k} Rs {v:,}" for k, v in b.items()))
    lines.append("  " + it["budget_assumptions"])
    if "budget_check" in it:
        lines.append("  Budget check: " + str(it["budget_check"]))
    for n in it["notes"]:
        lines.append("  Note: " + n)
    return "\n".join(lines)


if __name__ == "__main__":
    from agent import city_planner
    plan = city_planner.plan_trip(5, ["heritage", "photography"])
    print(format_itinerary(build_itinerary(plan, travellers=3, budget=30000, hotel_preference="budget")))