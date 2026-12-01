"""统一入口薄路由 API。"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request

from agentlab.api.assistant.schemas import RouteRequest, RouteResponse
from agentlab.api.deps import get_current_user
from agentlab.assistant.router import suggest_route
from agentlab.security.auth import UserContext
from agentlab.security.guard import redact_pii

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/assistant/route", response_model=RouteResponse)
async def route_message(
    request: Request,
    body: RouteRequest,
    user: UserContext = Depends(get_current_user),
) -> RouteResponse:
    """只返回路由建议；不执行任何图或 SQL。"""
    if not request.app.state.limiter.allow(user.user_id):
        raise HTTPException(status_code=429, detail="rate limit exceeded")
    suggestion = await suggest_route(body.message, body.recent_context)
    logger.info(
        "assistant_route route_id=%s user_id=%s route=%s "
        "confidence=%.2f requires_confirmation=%s",
        suggestion.route_id,
        user.user_id,
        suggestion.route,
        suggestion.confidence,
        suggestion.requires_confirmation,
    )
    return RouteResponse(
        route_id=suggestion.route_id,
        route=suggestion.route,
        confidence=suggestion.confidence,
        reason=redact_pii(suggestion.reason),
        requires_confirmation=suggestion.requires_confirmation,
    )
