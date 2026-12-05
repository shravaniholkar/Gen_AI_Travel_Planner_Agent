"""
app.py - the Streamlit web app of the Rajasthan Travel Planner (Pink City / Blue City / Lakes / Golden City theme).

Run (from the project folder, virtual environment active):
    streamlit run app.py

What the page does
  * left sidebar : trip form (days, people, budget, hotel level, pace, interests, cities, places to skip)
  * Itinerary    : day-by-day plan with sights, meals, hotel, short history of each place, "why this plan"
  * Map          : every stop and meal on a map, one colour per day
  * Budget       : cost breakdown chart + hotel table
  * Chat         : talk to the Gemini agent ("make day 2 more relaxed"); it re-plans and the other tabs update
  * My trips     : trips saved in the database (table trips); open them again

This page is only the FRONTEND. All work is done by the FastAPI backend (api/main.py), which must be running:
    uvicorn api.main:app --reload          (terminal 1)
    streamlit run app.py                   (terminal 2)
The plan itself is made by plain code behind POST /plan, so the form works even without a Gemini key.
Only the Chat tab (POST /chat) needs the Gemini key in the .env file.
Colours also come from .streamlit/config.toml (optional); the rest of the look is the CSS in THEME_CSS below.
"""
import json
import os
from html import escape

import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
INTEREST_WORDS = ["adventure", "culture", "heritage", "nature", "photography", "shopping", "spiritual"]


class ApiError(Exception):
    """The API answered with an error (message = what it said) or could not be reached."""


def call_api(method, path, **kwargs):
    try:
        response = requests.request(method, API_URL + path, timeout=kwargs.pop("timeout", 120), **kwargs)
    except requests.exceptions.RequestException:
        raise ApiError(f"The API is not running at {API_URL}. Start it in another terminal: uvicorn api.main:app --reload")
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise ApiError(str(detail))
    return response.json()

DAY_COLOURS = ["red", "blue", "green", "purple", "orange", "darkred", "cadetblue", "darkgreen", "pink", "gray"]
BUDGET_LABELS = {"hotel": "Hotel", "food": "Food", "entry_tickets": "Entry tickets",
                 "local_transport": "Local transport", "intercity_travel": "Inter-city travel"}
QUICK_PROMPTS = ["Make it more photography focused", "Make the trip more relaxed", "Find cheaper hotels",
                 "What is the best time to visit?"]
PALETTE = ["#C8553D", "#F2A900", "#1F7A7A", "#D9577A", "#6B1F2A", "#2F6DB5"]     # terracotta, marigold, lake teal, pink, maroon, blue
CITY_STYLE = {                                  # colour and nickname of each city
    "Jaipur": ("#D9577A", "The Pink City"),
    "Jodhpur": ("#2F6DB5", "The Blue City"),
    "Udaipur": ("#1F7A7A", "The City of Lakes"),
    "Jaisalmer": ("#D49A00", "The Golden City"),
}
DEFAULT_STYLE = ("#C8553D", "Rajasthan")

THEME_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Playfair+Display:wght@600;700&family=Poppins:wght@400;500;600&display=swap');
html, body, [class*="css"], .stMarkdown, .stApp { font-family: 'Poppins', 'Segoe UI', 'Nirmala UI', sans-serif; }
.stApp { background: #FFF8EC; }
h1, h2, h3, h4 { font-family: 'Playfair Display', Georgia, serif !important; color: #6B1F2A !important; }
section[data-testid="stSidebar"] { background: #FBE9D0; border-right: 4px solid #C8553D; }

/* ---- hero banner ---- */
.hero { position: relative; overflow: hidden; border-radius: 18px; padding: 26px 32px; margin-bottom: 6px;
        background: linear-gradient(120deg, #7A2233 0%, #C8553D 58%, #F2A900 125%); color: #FFF8EC;
        box-shadow: 0 6px 18px rgba(107,31,42,.25); }
.hero::after { content: ""; position: absolute; inset: 0; pointer-events: none;
        background-image: radial-gradient(circle at 18px 18px, rgba(255,248,236,.16) 2px, transparent 3px);
        background-size: 26px 26px; }
.hero > * { position: relative; z-index: 1; }
.hero .welcome { font-size: 1.05rem; letter-spacing: .08em; color: #FFE2A8; }
.hero h1 { color: #FFF8EC !important; margin: 2px 0 6px 0; font-size: 2.3rem; }
.hero p { margin: 0; color: #FFEFD6; font-size: .98rem; }
.lehariya { height: 10px; border-radius: 6px; margin: 4px 0 18px 0;
        background: repeating-linear-gradient(90deg, #C8553D 0 24px, #F2A900 24px 48px, #1F7A7A 48px 72px, #D9577A 72px 96px); }

/* ---- metric cards, expanders, tabs, buttons ---- */
[data-testid="stMetric"] { background: #FFFDF8; border: 1px solid #F0D9B5; border-left: 6px solid #C8553D;
        border-radius: 12px; padding: 12px 16px; box-shadow: 0 2px 6px rgba(107,31,42,.08); }
[data-testid="stMetricLabel"] p { color: #6B1F2A; font-weight: 600; }
[data-testid="stExpander"] { background: #FFFDF8; border: 1px solid #F0D9B5; border-radius: 10px; }
.stTabs [data-baseweb="tab"] { font-weight: 600; color: #6B1F2A; }
.stTabs [aria-selected="true"] { color: #C8553D; }
.stButton > button, .stFormSubmitButton > button, .stDownloadButton > button { border-radius: 999px; font-weight: 600; }

/* ---- day cards ---- */
.day-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin: 22px 0 8px 0; padding: 10px 16px;
        background: #FFF1DC; border: 1px solid #F0D9B5; border-left: 10px solid var(--c); border-radius: 12px; }
.day-badge { background: var(--c); color: #fff; padding: 3px 14px; border-radius: 999px; font-weight: 600; font-size: .9rem; }
.day-city { font-family: 'Playfair Display', Georgia, serif; font-size: 1.35rem; font-weight: 700; color: #6B1F2A; }
.day-sub { color: #8A5A44; font-style: italic; }
.stop, .meal, .stay { display: flex; gap: 12px; align-items: baseline; flex-wrap: wrap; padding: 8px 14px; margin: 6px 0;
        background: #FFFDF8; border: 1px solid #F0D9B5; border-radius: 10px; }
.stop { border-left: 5px solid var(--c); }
.stop .time { font-weight: 600; color: var(--c); min-width: 108px; }
.stop .name { font-weight: 600; color: #3A2418; }
.meta { color: #8A5A44; font-size: .88rem; }
.tag { background: #F2A900; color: #3A2418; padding: 1px 10px; border-radius: 999px; font-size: .72rem; font-weight: 600; }
.meal { background: #FFF6E3; }
.stay { background: #F1E4F5; border-color: #E2CBEB; }
.travel { background: #E3F1F1; border: 1px solid #BFDCDC; border-left: 5px solid #1F7A7A; border-radius: 10px;
        padding: 8px 14px; margin: 6px 0; color: #14504F; }
.footer { text-align: center; color: #8A5A44; font-size: .8rem; margin-top: 28px; }
</style>
"""


# ----------------------------------------------------------------------------------------------
# plain helpers (no Streamlit calls: easy to test)
# ----------------------------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def plan_text(itinerary_json):
    return call_api("POST", "/itinerary/text", json=json.loads(itinerary_json))["text"]


def clean_name(name):
    """Restaurant names from OpenStreetMap sometimes carry '| tag |' text: keep the first part."""
    return (name or "").split("|")[0].strip() or (name or "")


def short_cuisine(cuisine, limit=3):
    items = [c.strip().replace("_", " ") for c in (cuisine or "").replace(";", ",").split(",") if c.strip()]
    return ", ".join(items[:limit])


def money(value):
    return "Rs {:,.0f}".format(value or 0)


@st.cache_data(ttl=300, show_spinner=False)
def load_choices():
    cities = call_api("GET", "/cities")["cities"]
    places = sorted({p["name"] for c in cities for p in call_api("GET", "/places", params={"city": c, "limit": 200})["places"]})
    return cities, places


def make_plan(s, profile):
    """s = the settings dict of the form. Returns the itinerary; the API also remembers it for the chat agent."""
    body = {"user_name": profile, "days": s["days"], "travellers": s["travellers"], "budget_inr": s["budget"],
            "pace": s["pace"], "hotel_level": s["hotel_level"], "interests": s["interests"], "vegetarian": s["veg"],
            "only_cities": s["cities"], "exclude_places": s["skip"]}
    return call_api("POST", "/plan", json=body)["itinerary"]


def settings_from_args(last):
    """The agent's plan arguments -> the form's settings dict."""
    return {"days": last["days"], "travellers": last["travellers"], "budget": last["budget_inr"],
            "hotel_level": last["hotel_level"], "pace": last["pace"], "interests": last["interests"] or [],
            "veg": last["vegetarian"], "cities": last["only_cities"] or [], "skip": last["exclude_places"] or []}





def map_points(itinerary):
    """[(day, label, latitude, longitude, kind)] for every sight and meal that has coordinates."""
    points = []
    for d in itinerary["days"]:
        for stop in d.get("stops") or []:
            if stop.get("latitude") and stop.get("longitude"):
                points.append((d["day"], stop["name"], stop["latitude"], stop["longitude"], "sight"))
        for key in ("lunch", "dinner"):
            meal = d.get(key)
            if meal and meal.get("latitude") and meal.get("longitude"):
                points.append((d["day"], f"{key.title()}: {clean_name(meal['name'])}", meal["latitude"], meal["longitude"], key))
    return points


def budget_rows(itinerary):
    return [(BUDGET_LABELS.get(k, k), v) for k, v in itinerary["budget"].items() if k != "total" and v]


def hotel_rows(itinerary):
    return [{"City": h["city"], "Hotel": h["name"], "Nights": h["nights"], "Stars": f"{h['star_rating']:g}" if h.get("star_rating") else "-",
             "Price per night (Rs)": h.get("price_per_night"),
             "Price": "estimated" if h.get("price_is_estimate") else "listed", "Area": h.get("area") or "-"}
            for h in itinerary.get("hotels") or []]


def city_style(city):
    return CITY_STYLE.get(city, DEFAULT_STYLE)


def meal_details(meal):
    """Short grey text under a restaurant name: cuisine | area | distance."""
    details = []
    cuisine = short_cuisine(meal.get("cuisine"))
    if cuisine:
        details.append(cuisine)
    if meal.get("area") and len(meal["area"]) <= 40:                   # long street addresses are left out
        details.append(meal["area"])
    if meal.get("distance_km") is not None:
        details.append(f"{meal['distance_km']} km away")
    return " | ".join(details)


def stop_html(stop, colour):
    """One sight as an HTML card. Every value from the database is escaped."""
    meta = f"{stop['hours']} h"
    if stop.get("fee_per_person"):
        meta += f" | Rs {stop['fee_per_person']:,.0f} per person"
    tag = ' <span class="tag">popular</span>' if stop.get("popular") else ""
    return (f'<div class="stop" style="--c:{colour}"><span class="time">{escape(str(stop["time"]))}</span>'
            f'<span class="name">{escape(stop["name"])}</span><span class="meta">{escape(meta)}</span>{tag}</div>')


def meal_html(label, meal, icon):
    if not meal:
        return ""
    details = meal_details(meal)
    extra = f'<span class="meta">{escape(details)}</span>' if details else ""
    return (f'<div class="meal"><span class="meta">{icon} {escape(label)}</span>'
            f'<span class="name"><b>{escape(clean_name(meal["name"]))}</b></span>{extra}</div>')


def day_header_html(day):
    colour, nickname = city_style(day["city"])
    return (f'<div class="day-head" style="--c:{colour}"><span class="day-badge">Day {day["day"]}</span>'
            f'<span class="day-city">{escape(day["city"])}</span><span class="day-sub">{escape(nickname)}</span></div>')


# ----------------------------------------------------------------------------------------------
# the agent (Gemini). Built only when the Chat tab is used, so the rest works without an API key.
# ----------------------------------------------------------------------------------------------



# ----------------------------------------------------------------------------------------------
# page pieces
# ----------------------------------------------------------------------------------------------
def show_hero():
    st.markdown(THEME_CSS, unsafe_allow_html=True)
    st.markdown("""
<div class="hero">
  <div class="welcome">पधारो म्हारे देस &nbsp;·&nbsp; Padharo Mhare Des (welcome to our land)</div>
  <h1>Rajasthan Travel Planner</h1>
  <p>Jaipur, the Pink City &nbsp;·&nbsp; Udaipur, the City of Lakes &nbsp;·&nbsp; Jodhpur, the Blue City &nbsp;·&nbsp; Jaisalmer, the Golden City</p>
</div>
<div class="lehariya"></div>
""", unsafe_allow_html=True)


def sidebar_form(cities, places):
    st.sidebar.title("Plan your journey")
    profile = st.sidebar.text_input("Profile name (preferences are saved under it)", value="default").strip() or "default"
    with st.sidebar.form("trip_form"):
        days = st.number_input("Days", min_value=1, max_value=14, value=5)
        travellers = st.number_input("Travellers", min_value=1, max_value=20, value=2)
        budget = st.number_input("Total budget (Rs, 0 = no limit)", min_value=0, step=1000, value=40000)
        hotel_level = st.selectbox("Hotel level", ["budget", "mid", "luxury"], index=0)
        pace = st.selectbox("Pace", ["relaxed", "normal", "packed"], index=1)
        interests = st.multiselect("Interests", sorted(INTEREST_WORDS), default=["heritage", "photography"])
        veg = st.checkbox("Vegetarian group")
        chosen = st.multiselect("Only these cities (empty = let the planner choose)", cities)
        skip = st.multiselect("Places to skip", places)
        submitted = st.form_submit_button("Generate plan", type="primary", width="stretch")
    st.sidebar.caption("Meals are always added to each day. Hotel prices are real only for Jaipur; other cities are "
                       "estimated by star rating. Distances, hours and entry fees are estimates.")
    settings = {"days": int(days), "travellers": int(travellers), "budget": int(budget), "hotel_level": hotel_level,
                "pace": pace, "interests": interests, "veg": veg, "cities": chosen, "skip": skip}
    return profile, settings, submitted


def show_overview(itinerary):
    budget = itinerary["budget"]
    check = itinerary.get("budget_check") or {}
    days = itinerary["days"]
    columns = st.columns(4)
    columns[0].metric("Estimated total", money(budget["total"]))
    if check:
        label = "Left in budget" if check.get("within_budget") else "Over budget by"
        columns[1].metric(label, money(abs(check.get("left", 0))))
    columns[2].metric("Days", len(days))
    columns[3].metric("Cities", len({d["city"] for d in days}))
    if check:
        if check.get("within_budget"):
            st.success("The plan fits your budget.")
        else:
            st.error("The plan is over your budget. Try fewer days, a cheaper hotel level or fewer paid sights.")
    with st.expander("Why this plan?", expanded=True):
        st.write(itinerary["summary"])
        st.caption("Places are ranked by how well they match your interests, then by how popular they are, and are "
                   "grouped by distance so each day stays realistic.")
        for note in itinerary.get("notes") or []:
            st.markdown(f"- {note}")


def show_days(itinerary):
    for d in itinerary["days"]:
        colour, _ = city_style(d["city"])
        st.markdown(day_header_html(d), unsafe_allow_html=True)
        if d.get("travel"):
            suffix = "  (travel day: arrive and rest)" if d.get("travel_day") else ""
            st.markdown(f'<div class="travel">🐪 {escape(d["travel"] + suffix)}</div>', unsafe_allow_html=True)
        for stop in d.get("stops") or []:
            st.markdown(stop_html(stop, colour), unsafe_allow_html=True)
            if stop.get("history"):
                with st.expander(f"History of {stop['name']}"):
                    st.write(stop["history"])
        meals = meal_html("Lunch", d.get("lunch"), "🍛") + meal_html("Dinner", d.get("dinner"), "🍽️")
        if meals:
            st.markdown(meals, unsafe_allow_html=True)
        evening = d.get("evening")
        if evening:
            fee = f" | Rs {evening['fee_per_person']:,.0f} per person" if evening.get("fee_per_person") else ""
            st.markdown(f'<div class="meal"><span class="meta">🪔 Evening {escape(str(evening["time"]))}</span>'
                        f'<span class="name"><b>{escape(evening["name"])}</b></span>'
                        f'<span class="meta">{escape(fee)}</span></div>', unsafe_allow_html=True)
        if d.get("hotel"):
            st.markdown(f'<div class="stay"><span class="meta">🏨 Stay</span><span class="name"><b>{escape(d["hotel"])}</b></span></div>',
                        unsafe_allow_html=True)


def show_map(itinerary):
    points = map_points(itinerary)
    if not points:
        st.info("No coordinates are available for this plan.")
        return
    centre = (sum(p[2] for p in points) / len(points), sum(p[3] for p in points) / len(points))
    spread = max(max(p[2] for p in points) - min(p[2] for p in points), max(p[3] for p in points) - min(p[3] for p in points))
    try:
        import folium
        from streamlit_folium import st_folium
    except ImportError:
        import pandas as pd
        st.caption("Install folium and streamlit-folium for a map with day colours. Showing a simple map.")
        st.map(pd.DataFrame({"lat": [p[2] for p in points], "lon": [p[3] for p in points]}))
        return
    fmap = folium.Map(location=centre, zoom_start=12 if spread < 0.4 else 7)
    fmap.fit_bounds([[min(p[2] for p in points), min(p[3] for p in points)],
                     [max(p[2] for p in points), max(p[3] for p in points)]], padding=(30, 30))
    for day, label, lat, lon, kind in points:
        colour = DAY_COLOURS[(day - 1) % len(DAY_COLOURS)]
        icon = folium.Icon(color=colour, icon="cutlery" if kind != "sight" else "info-sign")
        folium.Marker([lat, lon], popup=f"Day {day}: {label}", tooltip=f"Day {day}: {label}", icon=icon).add_to(fmap)
    try:
        st_folium(fmap, height=500, use_container_width=True, returned_objects=[])
    except TypeError:
        st_folium(fmap, height=500, returned_objects=[])
    st.caption("Marker colour = day. Fork-and-knife = meal.")


def show_budget(itinerary):
    rows = budget_rows(itinerary)
    if rows:
        try:
            import plotly.express as px
            figure = px.pie(names=[r[0] for r in rows], values=[r[1] for r in rows], hole=0.45,
                            color_discrete_sequence=PALETTE)
            figure.update_layout(paper_bgcolor="rgba(0,0,0,0)", font_color="#3A2418", margin=dict(t=10, b=10))
            st.plotly_chart(figure, width="stretch")
        except ImportError:
            import pandas as pd
            st.bar_chart(pd.Series({r[0]: r[1] for r in rows}))
        st.table({"Item": [r[0] for r in rows] + ["Total"],
                  "Estimated cost": [money(r[1]) for r in rows] + [money(itinerary["budget"]["total"])]})
    if itinerary.get("budget_assumptions"):
        st.caption("Assumptions: " + itinerary["budget_assumptions"])
    hotels = hotel_rows(itinerary)
    if hotels:
        st.subheader("Hotels")
        st.dataframe(hotels, width="stretch")


def show_chat(profile):
    try:
        prefs = call_api("GET", f"/preferences/{profile}")["preferences"]
    except ApiError as error:
        st.error(str(error))
        return
    if prefs:
        st.caption("Remembered about you: " + "; ".join(f"{k}: {', '.join(v)}" for k, v in prefs.items()))
    messages = st.session_state.setdefault("messages", [])
    for message in messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message.get("tools"):
                st.caption("tools used: " + ", ".join(message["tools"]))

    columns = st.columns(len(QUICK_PROMPTS))
    for column, text in zip(columns, QUICK_PROMPTS):
        if column.button(text, key="quick_" + text):
            st.session_state["queued"] = text
    prompt = st.chat_input("Ask for a change, for example: make day 2 more relaxed") or st.session_state.pop("queued", None)
    if not prompt:
        return
    messages.append({"role": "user", "content": prompt})
    try:
        with st.spinner("Thinking..."):
            result = call_api("POST", "/chat", json={"user_name": profile, "message": prompt,
                                                      "trip_id": st.session_state.get("trip_id")})
    except ApiError as error:
        messages.append({"role": "assistant", "content": f"The agent is not ready: {error}"})
        st.rerun()
        return
    messages.append({"role": "assistant", "content": result["reply"], "tools": result.get("tools_used")})
    if "plan_trip" in (result.get("tools_used") or []) and result.get("itinerary"):
        st.session_state["itinerary"] = result["itinerary"]
        st.session_state["trip_id"] = None                              # a changed plan is a new, unsaved trip
        if result.get("plan_settings"):
            st.session_state["settings"] = settings_from_args(result["plan_settings"])
    st.rerun()


def show_save_box(profile, itinerary):
    settings = st.session_state.get("settings") or {}
    cities = list(dict.fromkeys(d["city"] for d in itinerary["days"]))
    title = st.text_input("Save this trip as", value=f"{len(itinerary['days'])} days - " + ", ".join(cities))
    if st.button("Save trip"):
        try:
            saved = call_api("POST", "/trips", json={
                "user_name": profile, "title": title, "days": len(itinerary["days"]),
                "travellers": settings.get("travellers", 2), "budget_inr": settings.get("budget") or None,
                "travel_style": settings.get("pace"), "interests": settings.get("interests", []),
                "settings": settings, "itinerary": itinerary})
            st.session_state["trip_id"] = saved["trip_id"]
            st.success("Saved. Find it in the 'My trips' tab.")
        except ApiError as error:
            st.error(str(error))


def saved_at(text):
    """The database stores UTC; show it in the computer's own time zone."""
    from datetime import datetime, timezone
    try:
        return datetime.fromisoformat(str(text)).replace(tzinfo=timezone.utc).astimezone().strftime("%d %b %Y, %H:%M")
    except ValueError:
        return str(text)[:16]


def show_trips(profile):
    try:
        trips = call_api("GET", "/trips", params={"user_name": profile})["trips"]
    except ApiError as error:
        st.error(str(error))
        return
    if not trips:
        st.info("No saved trips yet. Make a plan and press 'Save trip'.")
    for trip in trips:
        with st.container(border=True):
            left, open_col, delete_col = st.columns([6, 1, 1])
            left.markdown(f"**{trip['destination']}** - {trip['days']} days, {trip['travellers']} people - "
                          f"saved {saved_at(trip['created_at'])}")
            if open_col.button("Open", key=f"open{trip['id']}"):
                full = call_api("GET", f"/trips/{trip['id']}")
                saved = (full.get("preferences") or {}).get("settings") or None
                st.session_state.update({"itinerary": full["itinerary"], "settings": saved, "trip_id": trip["id"]})
                try:                                                    # the chat agent now works on this plan
                    call_api("PUT", f"/session/{profile}", json={"itinerary": full["itinerary"], "settings": {}})
                except ApiError:
                    pass
                st.rerun()
            if delete_col.button("Delete", key=f"del{trip['id']}"):
                call_api("DELETE", f"/trips/{trip['id']}")
                if st.session_state.get("trip_id") == trip["id"]:
                    st.session_state["trip_id"] = None
                st.rerun()


def main():
    st.set_page_config(page_title="Rajasthan Travel Planner", page_icon="🏰", layout="wide")
    show_hero()

    try:
        cities, places = load_choices()
    except ApiError as error:
        st.error(str(error))
        st.stop()
    profile, settings, submitted = sidebar_form(cities, places)

    if submitted:
        try:
            itinerary = make_plan(settings, profile)
            st.session_state.update({"settings": settings, "itinerary": itinerary, "trip_id": None})
        except ApiError as error:
            st.error(str(error))

    itinerary = st.session_state.get("itinerary")
    tab_plan, tab_map, tab_budget, tab_chat, tab_trips = st.tabs(
        ["🏰 Itinerary", "🗺️ Map", "💰 Budget and hotels", "💬 Chat with the agent", "📁 My trips"])
    with tab_plan:
        if itinerary:
            show_overview(itinerary)
            show_days(itinerary)
            st.download_button("Download plan as text", plan_text(json.dumps(itinerary)),
                               file_name="trip_plan.txt")
            show_save_box(profile, itinerary)
        else:
            st.info("Fill in the trip details on the left and press **Generate plan**, or ask the agent in the Chat tab.")
    with tab_map:
        if itinerary:
            show_map(itinerary)
        else:
            st.info("No plan yet.")
    with tab_budget:
        if itinerary:
            show_budget(itinerary)
        else:
            st.info("No plan yet.")
    with tab_chat:
        show_chat(profile)
    with tab_trips:
        show_trips(profile)
    st.markdown('<div class="footer">Data: Wikivoyage and Wikipedia (CC BY-SA), OpenStreetMap contributors (ODbL). '
                'Prices, distances and visit hours are estimates.</div>', unsafe_allow_html=True)


if __name__ == "__main__":
    main()