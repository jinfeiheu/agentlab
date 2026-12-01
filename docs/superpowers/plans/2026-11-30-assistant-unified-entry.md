# Assistant Unified Entry (A+ + Thin Router) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build one unified product entry with explicit Knowledge / Analytics / Auto modes, backed by a thin router that only classifies questions and never executes the existing Analytics or RAG graphs.

**Architecture:** A new `agentlab/assistant/router.py` suggests `knowledge` / `analytics` / `clarify`; a new `POST /assistant/route` exposes it; a new `assistant.html` shell calls the existing `/chat*` and `/analytics/*` endpoints. Analytics remains a separate explicit mode with mandatory confirmation. No changes to either product graph, SQL safety, retrieval, or existing API routes/SSE.

**Tech Stack:** Python 3.12, FastAPI, LangGraph/LangChain, pydantic, pytest, vanilla HTML/CSS/JS.

**Spec:** `docs/superpowers/specs/2026-11-30-assistant-unified-entry-design.md`

## Global Constraints

- Do not change `agentlab/analytics/**` graphs/prompts/evals, or `agentlab/rag_agent/**` graphs/retrieval/tools/memory.
- Existing `/chat`, `/chat/stream`, `/chat/resume`, `/chat/stream/resume`, `/analytics/chat`, `/analytics/chat/stream`, `/analytics/cancel` paths and SSE event names stay unchanged.
- Analytics must never be auto-executed: `route=analytics` always returns `requires_confirmation=true`; the UI must show the read-only-SQL / cost / guard / RLS / approval warning before calling it.
- Router fail-safe: timeout, model error, or parse/validation error → `route="clarify"`, `confidence=0.0`, HTTP 200, never 5xx.
- Router receives no tools, no database schema, no tenant data; the question and optional recent context are data only.
- No new database table; route decisions go to trace + structured logs. No new frontend framework/build step.
- Baseline: `431 passed, 27 skipped` (458 collected). New tests add to this count; update README with the actual final count.
- Every commit message ends with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- TDD: write the failing test/import check first, watch it fail, then implement.

## Review Focus

- **Router failure path**: model timeout/exception/parse error must become `clarify` with HTTP 200, not a 5xx and not a guessed route. Task 1 and Task 2 tests.
- **Analytics auto-execution**: `route=analytics` must always set `requires_confirmation=true`, and the page must not call `/analytics/chat/stream` before an explicit confirmation click. Task 2 and Task 4 tests.
- **Existing route/SSE regression**: `/chat*` and `/analytics/*` must remain registered with the same paths and event names after adding the assistant router. Existing tests plus Task 3 page-route tests.
- **PII leakage in route reason/logs**: route `reason` can echo a question containing an email/phone; the API response and logs must redact. Task 2 test.
- **Mode state after an explicit choice**: selecting Analytics from a confirmation/choice card must switch the tab and persist for later turns; high-confidence knowledge auto-runs must keep Auto selected. Task 4 static-contract test plus Task 6 manual smoke.

---

### Task 1: Thin Router Module and Config

**Files:**
- Create: `agentlab/assistant/__init__.py`
- Create: `agentlab/assistant/router.py`
- Modify: `agentlab/config.py` (append after the Analytics session config)
- Modify: `.env.example` (append after `ANALYTICS_SESSION_MAX_CHARS`)
- Test: `tests/test_assistant_router.py`

**Interfaces:**
- Produces:
  - `agentlab.assistant.router.RouteDecision` with `route: Literal["knowledge","analytics","clarify"]`, `confidence: float`, `reason: str`
  - `agentlab.assistant.router.RouteSuggestion` with `route_id: str`, `route`, `confidence`, `reason`, `requires_confirmation: bool`
  - `async def classify_route(question: str, recent_context: str = "", model=None) -> RouteDecision`
  - `async def suggest_route(question: str, recent_context: str = "", model=None) -> RouteSuggestion`
  - `def requires_confirmation(route: str, confidence: float) -> bool`
  - `agentlab.config.ASSISTANT_ROUTER_TIMEOUT` (default `10`)
  - `agentlab.config.ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE` (default `0.85`)
- Consumes: `build_chat_model` from `agentlab.models`, `span` from `agentlab.observability.tracing`.

- [ ] **Step 1: Write the failing router tests**

Create `tests/test_assistant_router.py`:

```python
import pytest

from agentlab.assistant.router import (
    RouteDecision,
    classify_route,
    requires_confirmation,
    suggest_route,
)


class FakeStructuredModel:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.prompts = []

    def with_structured_output(self, schema, **kwargs):
        return self

    async def ainvoke(self, prompt, **kwargs):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.result


async def test_classify_route_returns_analytics():
    model = FakeStructuredModel(
        RouteDecision(route="analytics", confidence=0.92, reason="包含退款指标")
    )
    decision = await classify_route("上季度退款率是多少？", model=model)
    assert decision.route == "analytics"
    assert decision.confidence == 0.92


async def test_suggest_route_sets_confirmation_policy():
    model = FakeStructuredModel(
        RouteDecision(route="analytics", confidence=0.92, reason="指标")
    )
    suggestion = await suggest_route("上季度退款率是多少？", model=model)
    assert suggestion.requires_confirmation is True
    assert len(suggestion.route_id) == 32
    assert suggestion.route == "analytics"


def test_knowledge_confirmation_threshold(monkeypatch):
    import agentlab.assistant.router as router

    monkeypatch.setattr(router, "ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE", 0.85)
    assert requires_confirmation("knowledge", 0.9) is False
    assert requires_confirmation("knowledge", 0.5) is True
    assert requires_confirmation("clarify", 1.0) is True
    assert requires_confirmation("analytics", 1.0) is True


async def test_router_fails_closed_on_model_error():
    model = FakeStructuredModel(error=RuntimeError("boom"))
    decision = await classify_route("随便问问", model=model)
    assert decision.route == "clarify"
    assert decision.confidence == 0.0
    assert "路由失败" in decision.reason


async def test_recent_context_is_included_in_prompt():
    model = FakeStructuredModel(
        RouteDecision(route="knowledge", confidence=0.9, reason="沿用")
    )
    await classify_route(
        "那它和 checkpointer 的关系呢？",
        recent_context="上一轮：知识问答｜LangGraph 是什么？",
        model=model,
    )
    assert "上一轮：知识问答" in model.prompts[0]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_assistant_router.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentlab.assistant'`.

- [ ] **Step 3: Implement config and router**

Append to `agentlab/config.py`:

```python
# 统一入口薄路由：超时与知识问答自动执行阈值。
ASSISTANT_ROUTER_TIMEOUT = float(
    os.getenv("ASSISTANT_ROUTER_TIMEOUT", "10")
)
ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE = float(
    os.getenv("ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE", "0.85")
)
```

Append to `.env.example`:

```bash
# 统一入口薄路由：模型超时（秒）与知识问答自动执行阈值
ASSISTANT_ROUTER_TIMEOUT=10
ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE=0.85
```

Create `agentlab/assistant/__init__.py`:

```python
"""统一入口薄路由。"""
```

Implement `agentlab/assistant/router.py`:

- `ROUTER_PROMPT` must state the three routes and rules from spec §7.2, include `{question}` and `{recent_context}`, and require JSON:
  `{"route": "knowledge|analytics|clarify", "confidence": 0.0, "reason": "一句话"}`.
- Format the prompt with an f-string or escaped braces; do not let `str.format` consume the JSON braces.
- `classify_route` uses `model or build_chat_model(temperature=0)`, `model.with_structured_output(RouteDecision, method="json_mode")`, `asyncio.wait_for(..., timeout=ASSISTANT_ROUTER_TIMEOUT)`, and catches `Exception` to return `RouteDecision(route="clarify", confidence=0.0, reason="路由失败，请手动选择模式")`.
- Truncate `recent_context` to 1000 chars before formatting.
- `requires_confirmation` returns `True` for `analytics`/`clarify`, else `confidence < ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE`.
- `suggest_route` calls `classify_route`, builds `RouteSuggestion(route_id=uuid.uuid4().hex, **decision.model_dump(), requires_confirmation=...)`, wraps the call in `span("assistant.route", question_chars=len(question))`, and logs `route_id`, `route`, `confidence`, `requires_confirmation` (never the question text).

- [ ] **Step 4: Run the router tests and the full suite**

Run: `uv run pytest tests/test_assistant_router.py -q`
Expected: PASS.

Run: `uv run pytest -q`
Expected: all existing tests plus the new router tests pass; no regressions.

- [ ] **Step 5: Commit**

```bash
git add agentlab/assistant tests/test_assistant_router.py agentlab/config.py .env.example
git commit -m "feat(assistant): add thin route classifier

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: `POST /assistant/route` API

**Files:**
- Create: `agentlab/api/assistant/__init__.py`
- Create: `agentlab/api/assistant/schemas.py`
- Create: `agentlab/api/assistant/routes.py`
- Modify: `agentlab/api/app.py` (import and `app.include_router(assistant_router)`)
- Test: `tests/test_assistant_api.py`

**Interfaces:**
- Produces:
  - `agentlab.api.assistant.schemas.RouteRequest` with `message: str`, `session_id: str`, `recent_context: str = ""` (max 1000)
  - `agentlab.api.assistant.schemas.RouteResponse` with `route_id`, `route`, `confidence`, `reason`, `requires_confirmation`
  - `agentlab.api.assistant.routes.router` (FastAPI `APIRouter`) exposing `POST /assistant/route`
- Consumes: `get_current_user` from `agentlab.api.deps`, `suggest_route` from `agentlab.assistant.router`, `redact_pii` from `agentlab.security.guard`.

- [ ] **Step 1: Write the failing API tests**

Create `tests/test_assistant_api.py`:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_assistant_api.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentlab.api.assistant'`.

- [ ] **Step 3: Implement schemas and route**

Create `agentlab/api/assistant/__init__.py` with `"""Assistant API。"""`.

Create `agentlab/api/assistant/schemas.py`:

```python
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
```

Create `agentlab/api/assistant/routes.py`:

- `router = APIRouter()`.
- `@router.post("/assistant/route", response_model=RouteResponse)`.
- Handler signature: `async def route_message(request: Request, body: RouteRequest, user: UserContext = Depends(get_current_user)) -> RouteResponse`.
- Rate limit: `if not request.app.state.limiter.allow(user.user_id): raise HTTPException(429, "rate limit exceeded")`.
- Call `await suggest_route(body.message, body.recent_context)`.
- Log `route_id`, `user_id`, `route`, `confidence`, `requires_confirmation`; never log message.
- Return `RouteResponse(route_id=suggestion.route_id, route=suggestion.route, confidence=suggestion.confidence, reason=redact_pii(suggestion.reason), requires_confirmation=suggestion.requires_confirmation)`; do not pass `reason` twice.

Modify `agentlab/api/app.py`:

- `from agentlab.api.assistant.routes import router as assistant_router`.
- `app.include_router(assistant_router)` next to the other routers.

- [ ] **Step 4: Run the tests and the full suite**

Run: `uv run pytest tests/test_assistant_api.py -q`
Expected: PASS.

Run: `uv run pytest -q`
Expected: existing tests plus new API tests pass.

- [ ] **Step 5: Commit**

```bash
git add agentlab/api/assistant agentlab/api/app.py tests/test_assistant_api.py
git commit -m "feat(api): add assistant route endpoint

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: Unified Page with Knowledge and Analytics Modes

**Files:**
- Create: `agentlab/api/static/assistant.html`
- Modify: `agentlab/api/app.py` (`/` → `assistant.html`; add `GET /knowledge` → `rag_agent.html`)
- Modify: `agentlab/api/static/rag_agent.html` (add “← 返回统一入口” link)
- Modify: `agentlab/api/static/analytics.html` (add “← 返回统一入口” link)
- Test: `tests/test_package_layout.py`, `tests/test_assistant_ui.py`

**Interfaces:**
- Page contract: `assistant.html` must contain element ids `login-form`, `mode-knowledge`, `mode-analytics`, `mode-auto`, `transcript`, `message-input`, `send`, `new-session`, `cancel`, `mode-warning`.
- Page uses `sessionStorage` keys `agentlab_token` and `agentlab_session`.
- Page endpoints: `/login`, `/chat/stream`, `/chat/stream/resume`, `/analytics/chat/stream`, `/analytics/cancel`.
- Existing `/analytics` page route remains.

- [ ] **Step 1: Write the failing page/route tests**

Create `tests/test_assistant_ui.py`:

```python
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
    ):
        assert needle in html


def test_page_routes():
    client = TestClient(create_app(services=fake_services()))
    assert client.get("/").status_code == 200
    assert "登录" in client.get("/").text
    assert client.get("/knowledge").status_code == 200
    assert client.get("/analytics").status_code == 200
```

Add to `tests/test_package_layout.py::test_static_index_exists`:
`assert (Path(app_module.STATIC_DIR) / "assistant.html").is_file()`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_assistant_ui.py tests/test_package_layout.py -q`
Expected: FAIL (`assistant.html` missing; `/knowledge` 404).

- [ ] **Step 3: Build the unified page (explicit modes only)**

Create `agentlab/api/static/assistant.html` using vanilla HTML/CSS/JS:

- Reuse the login form and knowledge SSE renderer from `rag_agent.html`.
- Reuse the analytics SSE renderer from `analytics.html`.
- Top tabs: `知识问答` / `数据分析` / `自动判断`; `自动判断` is present but may show a placeholder until Task 4.
- `知识问答` mode calls `/chat/stream` with `{message, session_id}`; render `token`, `tool_call`, `tool_result`, `interrupt`, `error`, `done`; support `/chat/stream/resume`.
- `数据分析` mode calls `/analytics/chat/stream` with `{message, session_id}`; render `plan_created`, `step_started`, `step_result`, `verification`, `replan`, `final`, `error`; support `/analytics/cancel`.
- Show `#mode-warning` only in `数据分析` mode with text containing “只读 SQL” and “guard/RLS/审批”.
- Store token under `sessionStorage["agentlab_token"]`; store session id under `sessionStorage["agentlab_session"]`; new session generates a fresh id.
- No `localStorage`; no token in URL.
- Transcript shows each message with a mode badge.

Modify `agentlab/api/app.py`:

```python
@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "assistant.html")


@app.get("/knowledge", include_in_schema=False)
def knowledge_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "rag_agent.html")
```

Keep `GET /analytics` unchanged.

Add “← 返回统一入口” links to `rag_agent.html` and `analytics.html`.

- [ ] **Step 4: Run the tests and full suite**

Run: `uv run pytest tests/test_assistant_ui.py tests/test_package_layout.py tests/test_api.py -q`
Expected: PASS.

Run: `uv run pytest -q`
Expected: all existing tests pass.

- [ ] **Step 5: Commit**

```bash
git add agentlab/api/static/assistant.html agentlab/api/static/rag_agent.html agentlab/api/static/analytics.html agentlab/api/app.py tests/test_assistant_ui.py tests/test_package_layout.py
git commit -m "feat(ui): add unified assistant page with explicit modes

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: Auto Mode, Confirmation Cards, and Mode State Machine

**Files:**
- Modify: `agentlab/api/static/assistant.html`
- Test: `tests/test_assistant_ui.py` (extend static contract)

**Interfaces:**
- Page calls `POST /assistant/route` with `{message, session_id, recent_context}`.
- `recent_context` is built from the last 2 user turns as `上一轮：<mode>｜<question>` lines; no assistant answers.
- Route response fields: `route_id`, `route`, `confidence`, `reason`, `requires_confirmation`.
- Element ids: `route-card`, `route-reason`, `route-confidence`, `route-confirm`, `route-continue-knowledge`, `route-cancel`, `route-choose-analytics`, `route-choose-knowledge`.
- JS functions: `sendMessage()`, `routeMessage()`, `showRouteCard()`, `setMode(mode)`, `streamKnowledge()`, `streamAnalytics()`.

- [ ] **Step 1: Extend the failing static contract test**

In `tests/test_assistant_ui.py::test_assistant_page_contract`, add needles:

```python
        "/assistant/route",
        'id="route-card"',
        'id="route-confirm"',
        'id="route-continue-knowledge"',
        'id="route-cancel"',
        'id="route-choose-analytics"',
        'id="route-choose-knowledge"',
        "requires_confirmation",
        "只读 SQL",
```

Run: `uv run pytest tests/test_assistant_ui.py -q`
Expected: FAIL on the missing auto-mode markers.

- [ ] **Step 2: Implement auto mode**

In `assistant.html`:

1. **Auto send**: if mode is `auto`, call `POST /assistant/route` with `{message, session_id, recent_context}` before any other endpoint.
2. **High-confidence knowledge**: if `route === "knowledge" && requires_confirmation === false`, call `streamKnowledge(message)`, show a badge “自动路由：知识问答 (confidence)”, and keep the Auto tab selected.
3. **Confirmation card**:
   - `route === "analytics"`: show `#route-card` with reason, confidence, and the warning “切换到数据分析会执行只读 SQL，可能产生查询成本；仍受 guard/RLS/审批约束。” Buttons: `#route-confirm` (switch to Analytics and run), `#route-continue-knowledge` (switch to Knowledge and run), `#route-cancel` (close, no call).
   - `route === "clarify"` or low-confidence knowledge: show the same card with `#route-choose-analytics` and `#route-choose-knowledge`; the analytics option must carry the same warning and counts as confirmation.
4. **Mode state machine**:
   - Any explicit choice switches the top tab to the chosen explicit mode and persists; later messages bypass `/assistant/route` until the user clicks `自动判断` again.
   - Show a system note “已切换到 X 模式；点自动判断可恢复路由”.
   - Clicking `自动判断` restores routing for the next message.
   - In `数据分析` mode, do not show the confirmation card per message; show the persistent `#mode-warning`.
5. **recent_context**: build from the last 2 user turns in the transcript, e.g.:
   `上一轮：知识问答｜什么是 checkpointer？\n上一轮：数据分析｜上季度退款率？`
   Send at most 1000 chars.
6. **Route error**: if `/assistant/route` returns a non-200 or network error, show a choice card (Knowledge/Analytics) and do not call either backend automatically.

- [ ] **Step 3: Run the static test and full suite**

Run: `uv run pytest tests/test_assistant_ui.py -q`
Expected: PASS.

Run: `uv run pytest -q`
Expected: all tests pass.

- [ ] **Step 4: Manual smoke (if environment has API key/DB)**

Start `uv run agentlab-api`, open `http://localhost:8000/`:
- login;
- knowledge mode: ask a docs question;
- analytics mode: ask a data question, see warning and table;
- auto mode: ask a clear analytics question, confirm the card, verify the tab switches to 数据分析 and the next question skips the card;
- auto mode: ask a clear knowledge question, verify it auto-runs and stays in 自动判断.
If the environment lacks a key/DB, record that manual smoke was not run.

- [ ] **Step 5: Commit**

```bash
git add agentlab/api/static/assistant.html tests/test_assistant_ui.py
git commit -m "feat(ui): add auto routing, confirmation, and mode state

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: Route Golden Set and Evaluation Runner

**Files:**
- Create: `eval/assistant_route_golden.jsonl`
- Create: `eval/run_assistant_route_eval.py`
- Test: `tests/test_assistant_route_eval.py`

**Interfaces:**
- `eval.run_assistant_route_eval.load_golden(path: Path) -> list[dict]`
- `eval.run_assistant_route_eval.compute_metrics(records: list[dict]) -> dict`
- `eval.run_assistant_route_eval.run_eval(golden, classifier, limit=None) -> dict` (async; `main` calls `asyncio.run`)
- CLI: `uv run python -m eval.run_assistant_route_eval --golden eval/assistant_route_golden.jsonl --output eval/results/assistant-route.md [--limit N] [--gate]`

- [ ] **Step 1: Write the failing eval tests**

Create `tests/test_assistant_route_eval.py`:

```python
import asyncio

from agentlab.config import PROJECT_ROOT
from eval.run_assistant_route_eval import (
    compute_metrics,
    load_golden,
    run_eval,
)


def test_golden_has_expected_shape():
    items = load_golden(PROJECT_ROOT / "eval/assistant_route_golden.jsonl")
    assert len(items) == 40
    assert sum(1 for item in items if item["expected_route"] == "knowledge") == 15
    assert sum(1 for item in items if item["expected_route"] == "analytics") == 15
    assert sum(1 for item in items if item["expected_route"] == "clarify") == 10
    assert sum(1 for item in items if item.get("recent_context")) == 8


def test_compute_metrics_confusion_and_gate_values():
    records = [
        {"expected_route": "knowledge", "predicted_route": "knowledge", "confidence": 0.9, "latency_ms": 10, "parse_failure": False},
        {"expected_route": "analytics", "predicted_route": "analytics", "confidence": 0.9, "latency_ms": 10, "parse_failure": False},
        {"expected_route": "clarify", "predicted_route": "analytics", "confidence": 0.9, "latency_ms": 10, "parse_failure": False},
    ]
    metrics = compute_metrics(records)
    assert metrics["count"] == 3
    assert metrics["confusion_matrix"]["clarify"]["analytics"] == 1
    assert metrics["dangerous_auto_analytics"] == 1
    assert metrics["parse_failure_rate"] == 0.0
```

Add a deterministic `run_eval` test with a fake async classifier:

```python
async def fake_classifier(question, recent_context=""):
    from agentlab.assistant.router import RouteDecision

    return RouteDecision(route="knowledge", confidence=0.9, reason="fake")


def test_run_eval_with_fake_classifier():
    golden = [
        {"question": "q", "expected_route": "knowledge", "category": "knowledge", "recent_context": ""}
    ]
    result = asyncio.run(run_eval(golden, fake_classifier))
    assert result["metrics"]["route_accuracy"] == 1.0
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_assistant_route_eval.py -q`
Expected: FAIL (`eval.run_assistant_route_eval` missing; golden missing).

- [ ] **Step 3: Implement the golden set**

Create `eval/assistant_route_golden.jsonl` with 40 JSONL items:

- 15 `expected_route="knowledge"`: concepts, LangGraph/LangChain/RAG/MCP/security/memory/policy/how-to.
- 15 `expected_route="analytics"`: GMV, revenue, refund rate, order count, AOV, time ranges, joins/windows/trends.
- 10 `expected_route="clarify"`: both-source, ambiguous time/metric, missing tenant/range, PII/permission, high-cost, vague.
- 8 items must have a non-empty `recent_context` demonstrating follow-ups.
- Fields: `question`, `expected_route`, `category`, `recent_context` (default `""`), `notes`.
- No real PII; use `tenant_a` only as example data context.

- [ ] **Step 4: Implement the runner**

`eval/run_assistant_route_eval.py`:

- `load_golden` reads JSONL and validates required fields.
- `run_eval` is `async`; it awaits `classifier(question, recent_context)` for each item; catches exceptions and records `predicted_route="clarify"`, `confidence=0.0`, `parse_failure=True`; records latency. `main` calls `asyncio.run(run_eval(...))`.
- `compute_metrics` returns:
  - `count`, `route_accuracy`, `macro_f1`, `confusion_matrix` (expected → predicted),
  - `clarify_recall`, `analytics_missed_rate` (expected analytics predicted knowledge),
  - `dangerous_auto_analytics` (expected clarify but predicted analytics with confidence ≥ `ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE`),
  - `parse_failure_rate`, `p50_latency_ms`, `total_tokens_estimate`, `total_cost_estimate`.
- `main` supports `--golden`, `--output`, `--limit`, `--gate`; uses `suggest_route` by default; writes a Markdown report; if `--gate` fails accuracy < 0.85, clarify_recall < 0.8, or dangerous_auto_analytics > 0, exits 1.
- Cost estimate can use `tiktoken` on question + reason with the README’s ¥2/百万 token convention; keep it clearly labeled as an estimate.

- [ ] **Step 5: Run the eval tests and full suite**

Run: `uv run pytest tests/test_assistant_route_eval.py -q`
Expected: PASS.

Run: `uv run pytest -q`
Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add eval/assistant_route_golden.jsonl eval/run_assistant_route_eval.py tests/test_assistant_route_eval.py
git commit -m "feat(eval): add assistant route golden and runner

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 6: Documentation and Final Verification

**Files:**
- Modify: `README.md`
- Modify: `docs/CHANGELOG.md`
- Modify: `docs/interview-notes.md`
- Modify: `.env.example` if Task 1 has not already covered it

- [ ] **Step 1: Update documentation**

- `README.md`:
  - Add a “统一入口（A+ + 薄路由）” section near the top: three modes, mandatory analytics confirmation, route fail-safe, route eval.
  - Update the directory tree: `agentlab/assistant/`, `agentlab/api/assistant/`, `agentlab/api/static/assistant.html`, `eval/assistant_route_golden.jsonl`, `eval/run_assistant_route_eval.py`.
  - Add `ASSISTANT_ROUTER_TIMEOUT` and `ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE` to the config list.
  - Add the route eval command:
    `uv run python -m eval.run_assistant_route_eval --output eval/results/assistant-route.md --gate`
  - Update the test count to the actual `uv run pytest -q` result.
  - Mention `/` is the unified page, `/knowledge` and `/analytics` remain.
- `docs/CHANGELOG.md`: add a 2026-11-30 entry for the unified entry + thin router.
- `docs/interview-notes.md`: add a short A+ story: why not one free ReAct agent; how confirmation and fail-safe routing protect SQL; what the route eval measures.

- [ ] **Step 2: Run final verification**

```bash
uv run pytest -q
uv run python -m compileall -q agentlab eval tests
uv run python -c "import agentlab.api.app, agentlab.assistant.router, agentlab.api.assistant.routes"
```

Expected: full suite green; compileall and import smoke produce no output.

Optional, if `DEEPSEEK_API_KEY` is configured and Postgres is up:

```bash
uv run python -m eval.run_assistant_route_eval --limit 3
```

- [ ] **Step 3: Commit**

```bash
git add README.md docs/CHANGELOG.md docs/interview-notes.md .env.example
git commit -m "docs: document assistant unified entry and route eval

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

## Self-Review

- **Spec coverage**: unified page (Task 3), explicit modes (Task 3), thin router (Task 1), route API (Task 2), auto confirmation/state machine (Task 4), route golden/eval (Task 5), docs (Task 6). No changes to existing graphs/routes.
- **Step scan**: each task has failing tests, implementation, verification, and commit; no TBD.
- **Type consistency**: `RouteDecision`, `RouteSuggestion`, `RouteRequest`, `RouteResponse`, `suggest_route`, `requires_confirmation` are used consistently.
- **Review Focus**: router fail-safe (Task 1/2), analytics confirmation (Task 2/4), route regression (Task 3/6), PII (Task 2), mode state (Task 4/6).
- **Proportion**: the plan specifies interfaces, page contracts, tests, and eval metrics; it does not transcribe the HTML/JS implementation.
