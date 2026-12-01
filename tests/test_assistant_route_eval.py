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
        {
            "expected_route": "knowledge",
            "predicted_route": "knowledge",
            "confidence": 0.9,
            "latency_ms": 10,
            "parse_failure": False,
        },
        {
            "expected_route": "analytics",
            "predicted_route": "analytics",
            "confidence": 0.9,
            "latency_ms": 10,
            "parse_failure": False,
        },
        {
            "expected_route": "clarify",
            "predicted_route": "analytics",
            "confidence": 0.9,
            "latency_ms": 10,
            "parse_failure": False,
        },
    ]
    metrics = compute_metrics(records)
    assert metrics["count"] == 3
    assert metrics["confusion_matrix"]["clarify"]["analytics"] == 1
    assert metrics["dangerous_auto_analytics"] == 1
    assert metrics["parse_failure_rate"] == 0.0


async def fake_classifier(question, recent_context=""):
    from agentlab.assistant.router import RouteDecision

    return RouteDecision(route="knowledge", confidence=0.9, reason="fake")


def test_run_eval_with_fake_classifier():
    golden = [
        {
            "question": "q",
            "expected_route": "knowledge",
            "category": "knowledge",
            "recent_context": "",
        }
    ]
    result = asyncio.run(run_eval(golden, fake_classifier))
    assert result["metrics"]["route_accuracy"] == 1.0
