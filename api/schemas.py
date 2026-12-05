"""Request and response shapes of the API (pydantic). FastAPI turns them into the Swagger documentation."""
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class PlanRequest(BaseModel):
    user_name: str = Field("guest", description="Whose chat agent should know about this plan")
    days: int = Field(5, ge=1, le=14)
    travellers: int = Field(2, ge=1, le=20)
    budget_inr: int = Field(0, ge=0, description="Total budget in rupees, 0 = no limit")
    pace: Literal["relaxed", "normal", "packed"] = "normal"
    hotel_level: Literal["budget", "mid", "luxury"] = "mid"
    interests: List[str] = Field(default_factory=list, examples=[["heritage", "photography"]])
    vegetarian: bool = False
    only_cities: List[str] = Field(default_factory=list, description="Empty = the planner chooses the cities")
    exclude_places: List[str] = Field(default_factory=list, description="Names of places to skip")
    start_city: str = ""

    model_config = {"json_schema_extra": {"example": {
        "user_name": "shravani", "days": 5, "travellers": 2, "budget_inr": 40000, "pace": "normal",
        "hotel_level": "budget", "interests": ["heritage", "photography"], "vegetarian": False,
        "only_cities": [], "exclude_places": [], "start_city": ""}}}


class ChatRequest(BaseModel):
    user_name: str = "guest"
    message: str = Field(..., min_length=1, examples=["Plan a 5 day heritage trip for 2, budget 40000"])
    trip_id: Optional[int] = Field(None, description="If the plan is a saved trip, the conversation is saved with it")

    model_config = {"json_schema_extra": {"example": {
        "user_name": "shravani", "message": "Plan a 5 day heritage trip for 2 people, budget 40000"}}}


class ChatResponse(BaseModel):
    reply: str
    tools_used: List[str]
    itinerary: Optional[Dict[str, Any]] = None
    preferences: Dict[str, List[str]]
    plan_settings: Optional[Dict[str, Any]] = Field(None, description="The settings of the latest plan")


class SessionIn(BaseModel):
    itinerary: Dict[str, Any]
    settings: Dict[str, Any] = Field(default_factory=dict)


class KnowledgeRequest(BaseModel):
    query: str = Field(..., min_length=2, examples=["best time to visit Jaisalmer"])
    city: Optional[str] = None
    k: int = Field(4, ge=1, le=10)

    model_config = {"json_schema_extra": {"example": {"query": "best time to visit Jaisalmer", "k": 3}}}


class TripCreate(BaseModel):
    user_name: str = "guest"
    title: str
    days: int
    travellers: int = 2
    budget_inr: Optional[int] = None
    travel_style: Optional[str] = None
    interests: List[str] = Field(default_factory=list)
    settings: Dict[str, Any] = Field(default_factory=dict)
    itinerary: Dict[str, Any]


class PreferenceIn(BaseModel):
    user_name: str = "guest"
    key: str = Field(..., examples=["diet"])
    value: str = Field(..., examples=["vegetarian"])