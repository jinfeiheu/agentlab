from fastapi.testclient import TestClient

from agentlab.api.app import create_app
from agentlab.config import PROJECT_ROOT
from tests.fakes import fake_services


def test_assistant_page_contract():
    html = (PROJECT_ROOT / "agentlab/api/static/assistant.html").read_text(
        encoding="utf-8"
    )
    for needle in (
        'id="login-form"',
        'id="mode-knowledge"',
        'id="mode-analytics"',
        'id="mode-auto"',
        'id="transcript"',
        'id="message-input"',
        'id="send"',
        'id="new-session"',
        'id="cancel"',
        'id="mode-warning"',
        "/chat/stream",
        "/analytics/chat/stream",
        "agentlab_token",
        "agentlab_session",
        "/assistant/route",
        'id="route-card"',
        'id="route-reason"',
        'id="route-confidence"',
        'id="route-confirm"',
        'id="route-continue-knowledge"',
        'id="route-cancel"',
        'id="route-choose-analytics"',
        'id="route-choose-knowledge"',
        "requires_confirmation",
        "只读 SQL",
    ):
        assert needle in html


def test_page_routes():
    client = TestClient(create_app(services=fake_services()))
    assert client.get("/").status_code == 200
    assert "登录" in client.get("/").text
    assert client.get("/knowledge").status_code == 200
    assert client.get("/analytics").status_code == 200
