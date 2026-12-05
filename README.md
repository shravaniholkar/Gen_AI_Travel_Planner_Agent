# AI Travel Planner (Rajasthan)

An agentic RAG travel planner for Rajasthan (Jaipur, Udaipur, Jodhpur, Jaisalmer).
Ask for a trip in plain language and get a day-by-day plan with places, meals, hotel, travel times and a budget.
You can then change it by chatting, for example "make it more relaxed".

## How it works
- **Data:** scraped and collected from Wikivoyage, Wikipedia and OpenStreetMap (plus Jaipur hotel prices),
  stored in SQLite (162 attractions, 89 hotels, 197 restaurants)
- **Planner (plain code):** chooses cities, order and days per city, then builds a timed itinerary with meals,
  hotel and budget. Distances use the haversine formula with assumed road factor and speed.
- **RAG:** travel guides and place history are chunked, embedded and stored in ChromaDB for source-cited answers
- **Agent:** a Gemini agent with 8 tools (plan trip, search places, hotels, restaurants, distance, guide search,
  show plan, remember preference) and long-term preference memory
- **API:** FastAPI with 20 endpoints and Swagger UI; tested with a Postman collection (22 requests)
- **Frontend:** Streamlit app with itinerary, map, budget chart, chat and saved trips

The LLM only decides and explains. All numbers come from the database and code.

## Setup (Windows)
```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python database/init_db.py
python -m agent.rag
```
Open `.env` and fill in `GOOGLE_API_KEY` (from Google AI Studio). Never share this file.

## Run (two terminals, venv active in both)
```
uvicorn api.main:app --reload
streamlit run app.py
```
- API and Swagger UI: http://127.0.0.1:8000/docs
- Frontend: http://localhost:8501
- Postman: import `travel_planner.postman_collection.json` (variable `baseUrl` = http://127.0.0.1:8000)

## Folders
- `api/` FastAPI app (`main.py` endpoints, `schemas.py` request and response models)
- `agent/` tools, city planner, itinerary builder, RAG and the Gemini agent
- `database/` SQLite database, schema and queries
- `data_collection/` scrapers and data checks
- `app.py` Streamlit frontend

## Limitations
- Hotel prices are real only for Jaipur; other cities are estimated by star category
- Distances, visit durations, popularity and entry fees are estimates
- Restaurants have no ratings
- Chat sessions are kept in memory and reset when the server restarts; saved trips stay in the database
- The chat feature needs a Gemini API key and internet; everything else works without them

## Data sources
Wikivoyage, Wikipedia (CC BY-SA 4.0) and OpenStreetMap (ODbL).

## Author
Shravani Holkar, M.Sc. Data Science