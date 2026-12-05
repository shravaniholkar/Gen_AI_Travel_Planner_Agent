"""
travel_agent.py - the travel planning AGENT: Gemini + our tools + memory.

How the agent works (this loop IS the agent)
  1. the user writes a message
  2. we send Gemini the system prompt (rules + remembered preferences), the recent chat and the message
  3. Gemini either answers, or asks to call a tool (plan_trip, search_hotels, search_travel_guide ...)
  4. we run the tool (plain code over travel.db / the vector database) and give the result back to Gemini
  5. repeat from 3 until Gemini gives a final answer (at most MAX_STEPS tool rounds)

Memory
  * short-term : the chat messages of this session
  * long-term  : the table user_preferences in travel.db (e.g. diet=vegetarian, interest=photography),
                 read and written through database/queries.py


Test in the terminal (from the project folder):   python -m agent.travel_agent
"""
import os
from datetime import datetime

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from agent import agent_tools
from database import queries
from database.connection import get_connection

MAX_STEPS = 6                 # at most 6 rounds of tool calls per user message
KEEP_MESSAGES = 12            # how many earlier chat messages the model sees
TOOL_RESULT_LIMIT = 7000      # characters of a tool result passed to the model

SYSTEM_PROMPT = """You are a friendly, careful travel-planning assistant for trips in India.
The data covers these cities: {cities}. Today's date is {today}.

RULES
1. Use tools for every fact about places, hotels, restaurants, distances, prices and budgets. Never invent them.
2. To create a trip, or to change one (pace, interests, days, budget, skipping a place, fewer cities), call plan_trip.
   A change means calling plan_trip again with the new values. Keep EVERY earlier setting the user did not mention
   (days, travellers, budget, interests, cities, diet): call show_current_plan first and copy its settings.
3. For knowledge questions (best season, weather, safety, how to reach, local tips) call search_travel_guide and answer
   ONLY from the passages it returns, naming the city page they come from. If nothing relevant comes back, say you do not know.
4. If the number of days is missing, ask one short question. If interests, budget or group size are missing, plan anyway
   with sensible defaults and say what you assumed.
5. When the user states a lasting preference (diet, interests, budget style, group), call remember_preference.
   Apply the remembered preferences below without asking again.
6. Say "estimated price" for any hotel with price_is_estimate=true. Travel times are estimates; entry fees may be out of date.
7. Present a plan day by day, shortly, and ONLY with what the plan_trip result contains: do not add places,
   activities, restaurants, hotels, prices or times of your own. Explain why these cities were chosen (use the
   plan's own explanation). Mention if the budget is exceeded and what could be cut.
8. If the user asks about a city that is not in the data, say it is not covered yet and offer the cities you have.

REMEMBERED ABOUT THIS USER
{memory}"""


def text_of(message):
    """Gemini may return the answer as a string or as a list of content blocks; always return plain text."""
    content = message.content
    if isinstance(content, str):
        return content.strip()
    parts = []
    for block in content or []:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") in (None, "text"):
            parts.append(block.get("text", ""))
    return "".join(parts).strip()


def build_llm():
    if not os.getenv("GOOGLE_API_KEY") and not os.getenv("GEMINI_API_KEY"):
        raise RuntimeError("No API key found. Create a .env file with  GOOGLE_API_KEY=your key  "
                           "(get one free in Google AI Studio).")
    model = os.getenv("GEMINI_MODEL")
    if not model:
        raise RuntimeError("Set GEMINI_MODEL in the .env file to a current Gemini Flash model from the "
                           "Google AI Studio model list (model names change over time).")
    from langchain_google_genai import ChatGoogleGenerativeAI
    return ChatGoogleGenerativeAI(model=model)


class TravelAgent:
    def __init__(self, llm=None, user_name="default", state=None):
        self.user = queries.get_or_create_user(user_name)         # {"id", "name"} from the users table
        self.state = state if state is not None else {}           # the latest plan lives here (the app shares it)
        self.tools = agent_tools.make_tools(self.state, self.user["id"])
        self.tool_map = {tool.name: tool for tool in self.tools}
        self.llm = (llm or build_llm()).bind_tools(self.tools)
        self.history = []                                         # this session's chat (the app keeps it on screen)

    # ---------- memory ----------
    def preferences(self):
        return queries.get_preferences(self.user["id"])           # {"interest": ["photography"], "diet": ["vegetarian"]}

    def system_message(self):
        conn = get_connection()
        cities = ", ".join(r[0] for r in conn.execute("SELECT DISTINCT city FROM attractions ORDER BY city"))
        conn.close()
        memory = "\n".join(f"- {k}: {', '.join(v)}" for k, v in self.preferences().items()) or "- nothing yet"
        return SystemMessage(SYSTEM_PROMPT.format(cities=cities or "none", today=datetime.now().strftime("%d %B %Y"),
                                                  memory=memory))

    # ---------- the agent loop ----------
    def run_tool(self, call):
        tool = self.tool_map.get(call["name"])
        if tool is None:
            return f"Unknown tool {call['name']}."
        try:
            return str(tool.invoke(call["args"]))
        except Exception as error:                                # the model can read the error and retry
            return f"The tool failed: {type(error).__name__}: {error}"

    def chat(self, user_text):
        messages = [self.system_message()] + self.history[-KEEP_MESSAGES:] + [HumanMessage(user_text)]
        tools_used, reply = [], ""
        try:
            for _ in range(MAX_STEPS + 1):
                ai = self.llm.invoke(messages)
                messages.append(ai)
                if not getattr(ai, "tool_calls", None):
                    reply = text_of(ai)
                    break
                for call in ai.tool_calls:
                    tools_used.append(call["name"])
                    result = self.run_tool(call)
                    messages.append(ToolMessage(content=result[:TOOL_RESULT_LIMIT], tool_call_id=call["id"],
                                                name=call["name"]))
            else:
                reply = "I could not finish that request. Could you rephrase it or ask for one thing at a time?"
        except Exception as error:
            text = str(error)
            if "429" in text or "quota" in text.lower() or "rate" in text.lower():
                reply = "The Gemini free limit was reached for now. Please wait a minute and try again."
            else:
                reply = f"Sorry, the AI service returned an error: {text[:200]}"
        if not reply:
            reply = "I have no answer for that. Could you ask in a different way?"

        self.history += [HumanMessage(user_text), AIMessage(reply)]
        return {"reply": reply, "itinerary": self.state.get("last_itinerary"), "tools_used": tools_used,
                "preferences": self.preferences()}


if __name__ == "__main__":
    agent = TravelAgent()
    print("Travel agent ready. Type your request (or 'quit').")
    while True:
        text = input("\nYou: ").strip()
        if text.lower() in ("quit", "exit", ""):
            break
        result = agent.chat(text)
        print("\nAgent:", result["reply"])
        print(f"   (tools used: {', '.join(result['tools_used']) or 'none'})")