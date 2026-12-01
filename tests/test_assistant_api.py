from fastapi.testclient import TestClient

import agentlab.api.app as api
from agentlab.api.app import create_app
from agentlab.assistant.router import RouteSuggestion
from tests.fakes import auth_client, bearer, fake_services


def test_route_requires_auth():
    client = TestClient(create_app(services=fake_services()))
    response = client.post(
        "/assistant/route",
        json={"message": "上季度退款率", "session_id": "s1"},
    )
    assert response.status_code == 401


def test_route_returns_suggestion(monkeypatch):
    async def fake_suggest(message, recent_context="", model=None):
        return RouteSuggestion(
            route_id="r1",
            route="analytics",
            confidence=0.9,
            reason="包含退款指标",
            requires_confirmation=True,
        )

    monkeypatch.setattr(
        "agentlab.api.assistant.routes.suggest_route", fake_suggest
    )
    client, token = auth_client(fake_services())
    response = client.post(
        "/assistant/route",
        json={"message": "上季度退款率", "session_id": "s1"},
        headers=bearer(token),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["route"] == "analytics"
    assert body["requires_confirmation"] is True
    assert body["route_id"] == "r1"


def test_route_redacts_reason(monkeypatch):
    async def fake_suggest(message, recent_context="", model=None):
        return RouteSuggestion(
            route_id="r2",
            route="knowledge",
            confidence=0.9,
            reason="请联系 a@b.com",
            requires_confirmation=False,
        )

    monkeypatch.setattr(
        "agentlab.api.assistant.routes.suggest_route", fake_suggest
    )
    client, token = auth_client(fake_services())
    response = client.post(
        "/assistant/route",
        json={"message": "隐私", "session_id": "s1"},
        headers=bearer(token),
    )
    assert response.json()["reason"] == "请联系 [EMAIL]"


def test_route_rate_limit(monkeypatch):
    async def fake_suggest(message, recent_context="", model=None):
        return RouteSuggestion(
            route_id="r3",
            route="knowledge",
            confidence=0.9,
            reason="ok",
            requires_confirmation=False,
        )

    monkeypatch.setattr(
        "agentlab.api.assistant.routes.suggest_route", fake_suggest
    )
    monkeypatch.setattr(api, "RATE_LIMIT_PER_MINUTE", 1)
    client, token = auth_client(fake_services())
    headers = bearer(token)
    first = client.post(
        "/assistant/route",
        json={"message": "a", "session_id": "s1"},
        headers=headers,
    )
    second = client.post(
        "/assistant/route",
        json={"message": "b", "session_id": "s1"},
        headers=headers,
    )
    assert first.status_code == 200
    assert second.status_code == 429


def test_route_model_failure_returns_clarify(monkeypatch):
    class FailingModel:
        def with_structured_output(self, schema, **kwargs):
            return self

        async def ainvoke(self, prompt, **kwargs):
            raise RuntimeError("model down")

    monkeypatch.setattr(
        "agentlab.assistant.router.build_chat_model",
        lambda **_: FailingModel(),
    )
    client, token = auth_client(fake_services())
    response = client.post(
        "/assistant/route",
        json={"message": "上季度退款率", "session_id": "s1"},
        headers=bearer(token),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["route"] == "clarify"
    assert body["confidence"] == 0.0
    assert body["requires_confirmation"] is True
