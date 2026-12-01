import re
import shutil
import subprocess

import pytest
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
        'id="route-logic"',
    ):
        assert needle in html


def test_page_routes():
    client = TestClient(create_app(services=fake_services()))
    assert client.get("/").status_code == 200
    assert "登录" in client.get("/").text
    assert client.get("/knowledge").status_code == 200
    assert client.get("/analytics").status_code == 200


def test_route_logic_js():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    html = (PROJECT_ROOT / "agentlab/api/static/assistant.html").read_text(
        encoding="utf-8"
    )
    match = re.search(
        r'<script id="route-logic">(.*?)</script>', html, re.S
    )
    assert match, "route-logic script missing"
    script = match.group(1) + """
const assert = require("assert");
assert.strictEqual(
  routeAction({route: "analytics", requires_confirmation: true}),
  "confirm_analytics"
);
assert.strictEqual(
  routeAction({route: "analytics", requires_confirmation: false}),
  "confirm_analytics"
);
assert.strictEqual(
  routeAction({route: "knowledge", requires_confirmation: false}),
  "auto_knowledge"
);
assert.strictEqual(
  routeAction({route: "knowledge", requires_confirmation: true}),
  "choose"
);
assert.strictEqual(routeAction({route: "clarify"}), "choose");
assert.strictEqual(cancelDisabled(true, true, "analytics"), false);
assert.strictEqual(cancelDisabled(true, false, "analytics"), true);
assert.strictEqual(cancelDisabled(true, true, "knowledge"), true);
assert.strictEqual(cancelDisabled(false, true, "analytics"), true);
console.log("ok");
"""
    result = subprocess.run(
        [node, "-e", script], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
