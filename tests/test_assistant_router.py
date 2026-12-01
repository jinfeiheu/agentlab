import asyncio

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


class SlowModel:
    def with_structured_output(self, schema, **kwargs):
        return self

    async def ainvoke(self, prompt, **kwargs):
        await asyncio.sleep(0.2)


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


async def test_router_times_out_to_clarify(monkeypatch):
    import agentlab.assistant.router as router

    monkeypatch.setattr(router, "ASSISTANT_ROUTER_TIMEOUT", 0.01)
    decision = await classify_route("慢慢想", model=SlowModel())
    assert decision.route == "clarify"
    assert decision.confidence == 0.0
    assert "路由失败" in decision.reason


async def test_router_parse_error_to_clarify():
    model = FakeStructuredModel(error=ValueError("invalid json"))
    decision = await classify_route("格式错误", model=model)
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
