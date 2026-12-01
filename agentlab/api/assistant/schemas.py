from pydantic import BaseModel, Field


class RouteRequest(BaseModel):
    message: str
    session_id: str
    recent_context: str = Field(default="", max_length=1000)


class RouteResponse(BaseModel):
    route_id: str
    route: str
    confidence: float
    reason: str
    requires_confirmation: bool
