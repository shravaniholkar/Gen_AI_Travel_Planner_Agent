"""
city_planner.py - choose WHICH cities to visit, in WHAT ORDER, and HOW MANY DAYS in each.

How one candidate plan is scored
  * each city has a list of places; each place has a "utility" (1, + more if it matches the traveller's
    interests, + more if popular) and a time cost (visit hours + a little transit; a far day trip costs more)
  * a day has a number of sightseeing hours that depends on the pace (relaxed 5 h, normal 7 h, packed 9 h)
  * moving to the next city uses up hours of that day (road time + 1 h for checking in)
  * in each city we fill the available hours with the best places (highest utility first, then whatever still fits)
  * score = total utility of the places that fit.  A city with few places saturates, so long trips
    spread over several cities by themselves, and short trips stay in one city.

We try EVERY order of every group of cities and every split of the days (only 4-5 cities, so this
is instant) and keep the best. It is plain code, not an AI: the agent calls it and explains the result.
"""
import itertools

from agent import tools as t

DAY_HOURS = {"relaxed": 5.0, "normal": 7.0, "packed": 9.0}
CHECK_IN_HOURS = 1.0
TRANSIT_HOURS = 0.4                    # getting between two places in the same city
FAR_SPEED_KMH = 35                     # slower, for day trips on small roads
MIN_USEFUL_HOURS = 0.6                 # a city needs at least this share of a day left to be worth visiting
MIN_DAYS_PER_CITY = 2                  # when changing cities, stay at least 2 days (1 day is not worth the move)
DECAY = 0.95                           # each extra place in the SAME city counts a little less (fatigue, repeats)


def place_utilities(city, interests, centre, exclude=None):
    """[(utility, hours_needed, place_dict)] for the places of one city, best value per hour first."""
    places = t.search_places(city, interests, category="see", limit=60) + \
             t.search_places(city, interests, category="do", limit=15)
    result = []
    skip = [e.lower() for e in (exclude or []) if e]
    for place in places:
        if any(word in place["name"].lower() for word in skip):          # the user asked to leave this out
            continue
        score = min(t.interest_score(place, interests), 3) / 3 if interests else 0.0
        visit = place["visit_hours"] or 1.5
        # interest match + popular + a small bonus for major sights (they take longer: forts, palaces)
        utility = 1.0 + 0.8 * score + (0.5 if place["popularity"] == "popular" else 0.0) + 0.1 * min(visit, 3)
        hours = visit + TRANSIT_HOURS
        distance = t.km(centre[0], centre[1], place["latitude"], place["longitude"]) if centre else 0
        if distance > 15:                                     # a day trip out of town: add the round trip
            hours += 2 * distance * t.ROAD_FACTOR / FAR_SPEED_KMH
        place["extra_trip_km"] = round(distance) if distance > 15 else 0
        result.append((utility, hours, place))
    # must-sees first: highest utility (interest match + popular + major sight) wins; longer first when equal.
    # (Sorting by utility per hour would drop a 3-hour fort in favour of three small temples.)
    result.sort(key=lambda x: (-round(x[0], 2), -x[1]))        # equal utility: the longer (major) sight first
    return result


def fill_time(utilities, hours_available):
    """Pick places greedily until the hours run out. Return (total utility, [places])."""
    total, chosen, left = 0.0, [], hours_available
    for utility, hours, place in utilities:
        if hours <= left:
            total += utility * DECAY ** len(chosen)        # the 10th place in a city is worth less than the 1st
            chosen.append(place)
            left -= hours
    return total, chosen


def compositions(total, parts):
    """All ways to split `total` days into `parts` whole numbers >= 1."""
    if parts == 1:
        yield (total,)
        return
    for first in range(1, total - parts + 2):
        for rest in compositions(total - first, parts - 1):
            yield (first,) + rest


def plan_trip(days, interests=None, pace="normal", cities=None, start_city=None, max_cities=4, top_n=3, exclude=None):
    """Return the best plan and the next best ones. All numbers are estimates (see travel_tools)."""
    cities = cities or [r["city"] for r in t.connect().execute("SELECT DISTINCT city FROM attractions")]
    day_hours = DAY_HOURS.get(pace, 7.0)
    centres = {c: t.city_centre(c) for c in cities}
    cities = [c for c in cities if centres[c]]
    utilities = {c: place_utilities(c, interests, centres[c], exclude) for c in cities}
    legs = {(a, b): t.city_distance(a, b) for a in cities for b in cities if a != b}

    candidates = []
    for k in range(1, min(max_cities, len(cities), days) + 1):
        for route in itertools.permutations(cities, k):
            if start_city and route[0] != start_city:
                continue
            travel = [legs[(route[i], route[i + 1])]["hours"] for i in range(k - 1)]
            for split in compositions(days, k):
                if k > 1 and min(split) < MIN_DAYS_PER_CITY:
                    continue
                total, details, valid = 0.0, [], True
                for i, city in enumerate(route):
                    lost = (travel[i - 1] + CHECK_IN_HOURS) if i > 0 else 0.0
                    available = split[i] * day_hours - lost
                    if available < MIN_USEFUL_HOURS * day_hours:
                        valid = False
                        break
                    value, chosen = fill_time(utilities[city], available)
                    total += value
                    details.append({"city": city, "days": split[i], "hours_on_road_in": round(lost, 1),
                                    "sightseeing_hours": round(available, 1), "places": chosen, "value": round(value, 2)})
                if valid:
                    candidates.append((round(total, 3), -sum(travel), route, split, travel, details))

    if not candidates:
        return None
    candidates.sort(key=lambda c: (c[0], c[1]), reverse=True)

    def pack(c):
        score, neg_travel, route, split, travel, details = c
        nights = [d["days"] for d in details]
        nights[-1] -= 1                                    # the last day ends without a night
        for d, n in zip(details, nights):
            d["nights"] = n
        return {"score": score, "route": list(route), "days_per_city": list(split),
                "travel_hours_total": round(-neg_travel, 1),
                "legs": [{"from": route[i], "to": route[i + 1], **{k: legs[(route[i], route[i + 1])][k] for k in ("road_km", "hours")}}
                         for i in range(len(route) - 1)],
                "cities": details}

    best = pack(candidates[0])
    best["explanation"] = explain(best, days, interests, pace, candidates)
    best["alternatives"] = [{"route": list(c[2]), "days_per_city": list(c[3]), "score": c[0],
                             "travel_hours_total": round(-c[1], 1)} for c in candidates[1:top_n + 1]]
    return best


def explain(plan, days, interests, pace, candidates):
    route = plan["route"]
    if len(route) == 1:
        text = (f"All {days} days in {route[0]}: the trip is short, so changing cities would spend "
                f"hours on the road instead of sightseeing.")
    else:
        hops = ", ".join(f"{l['from']} to {l['to']} about {l['road_km']} km / {l['hours']} h" for l in plan["legs"])
        text = (f"{len(route)} cities ({' -> '.join(route)}) with {plan['days_per_city']} days. Road time: {hops}. "
                f"This keeps about {plan['travel_hours_total']} hours of travel in a {days}-day trip.")
    best_single = next((c for c in candidates if len(c[2]) == 1), None)
    if len(route) > 1 and best_single:
        text += (f" Staying in only {best_single[2][0]} would fit {best_single[0]:.1f} 'sightseeing points', "
                 f"the chosen plan fits {plan['score']:.1f}.")
    if len(route) == 1:
        multi = next((c for c in candidates if len(c[2]) > 1), None)
        if multi:
            text += (f" The best multi-city option ({' -> '.join(multi[2])}, {list(multi[3])} days) scores "
                     f"{multi[0]:.1f} against {plan['score']:.1f}.")
    return text + f" (pace: {pace}; interests: {', '.join(interests) if interests else 'none given'}; travel times are estimates)"


if __name__ == "__main__":
    for d in (2, 3, 5, 7):
        plan = plan_trip(d, ["heritage", "photography"])
        print(f"\n=== {d} days ===\n{plan['explanation']}")
        for c in plan["cities"]:
            print(f"  {c['city']}: {c['days']} days, {c['sightseeing_hours']} h sightseeing, "
                  f"{len(c['places'])} places: {', '.join(p['name'] for p in c['places'][:6])}")
