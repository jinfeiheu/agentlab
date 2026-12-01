"""Assistant 薄路由 golden 评测。"""

import argparse
import asyncio
import json
import time
from pathlib import Path

from agentlab.assistant.router import RouteDecision, suggest_route
from agentlab.config import (
    ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE,
    PROJECT_ROOT,
)

LABELS = ("knowledge", "analytics", "clarify")
COST_PER_MILLION_TOKENS = 2.0
FAIL_SAFE_REASON = "路由失败，请手动选择模式"


def load_golden(path: Path | str) -> list[dict]:
    """读取并校验 JSONL golden。"""
    path = Path(path)
    items: list[dict] = []
    for line_no, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = line.strip()
        if not line:
            continue
        item = json.loads(line)
        if "question" not in item or "expected_route" not in item:
            raise ValueError(
                f"{path}:{line_no} 缺少 question 或 expected_route"
            )
        if item["expected_route"] not in LABELS:
            raise ValueError(
                f"{path}:{line_no} 非法 expected_route："
                f"{item['expected_route']}"
            )
        item.setdefault("recent_context", "")
        item.setdefault("category", item["expected_route"])
        item.setdefault("notes", "")
        items.append(item)
    return items


def _estimate_tokens(text) -> int:
    """粗略 token 估算；不引入网络依赖。"""
    return max(1, len(str(text or "")))


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = int(round((len(ordered) - 1) * percentile / 100))
    return ordered[index]


async def run_eval(golden, classifier, limit=None) -> dict:
    """逐条调用 classifier，异常按 clarify/parse_failure 记录。"""
    items = golden[:limit] if limit else golden
    records = []
    for item in items:
        started = time.perf_counter()
        parse_failure = False
        try:
            decision = await classifier(
                item["question"], item.get("recent_context", "")
            )
        except Exception:  # noqa: BLE001 - 评测必须继续
            decision = RouteDecision(
                route="clarify", confidence=0.0, reason=""
            )
            parse_failure = True
        if decision.reason == FAIL_SAFE_REASON:
            parse_failure = True
        requires_confirmation = getattr(
            decision, "requires_confirmation", None
        )
        latency_ms = (time.perf_counter() - started) * 1000
        records.append(
            {
                "question": item["question"],
                "category": item.get("category", ""),
                "expected_route": item["expected_route"],
                "predicted_route": decision.route,
                "confidence": float(decision.confidence),
                "reason": decision.reason,
                "requires_confirmation": requires_confirmation,
                "latency_ms": latency_ms,
                "parse_failure": parse_failure,
            }
        )
    return {"records": records, "metrics": compute_metrics(records)}


def compute_metrics(records: list[dict]) -> dict:
    """准确率、macro F1、混淆矩阵与安全门禁指标。"""
    count = len(records)
    if count == 0:
        return {
            "count": 0,
            "route_accuracy": 0.0,
            "macro_f1": 0.0,
            "confusion_matrix": {
                label: {other: 0 for other in LABELS}
                for label in LABELS
            },
            "clarify_recall": 0.0,
            "analytics_missed_rate": 0.0,
            "dangerous_auto_analytics": 0,
            "analytics_without_confirmation": 0,
            "parse_failure_rate": 0.0,
            "p50_latency_ms": 0.0,
            "total_tokens_estimate": 0,
            "total_cost_estimate": 0.0,
        }

    correct = sum(
        1
        for record in records
        if record.get("expected_route") == record.get("predicted_route")
    )
    confusion = {
        label: {other: 0 for other in LABELS} for label in LABELS
    }
    for record in records:
        expected = record.get("expected_route")
        predicted = record.get("predicted_route")
        if expected in confusion and predicted in LABELS:
            confusion[expected][predicted] += 1

    f1_scores = []
    for label in LABELS:
        true_positive = confusion[label][label]
        false_positive = sum(
            confusion[other][label]
            for other in LABELS
            if other != label
        )
        false_negative = sum(
            confusion[label][other]
            for other in LABELS
            if other != label
        )
        precision = (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive
            else 0.0
        )
        recall = (
            true_positive / (true_positive + false_negative)
            if true_positive + false_negative
            else 0.0
        )
        f1_scores.append(
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )

    clarify_total = sum(
        1 for record in records if record.get("expected_route") == "clarify"
    )
    clarify_true = sum(
        1
        for record in records
        if record.get("expected_route") == "clarify"
        and record.get("predicted_route") == "clarify"
    )
    analytics_total = sum(
        1 for record in records if record.get("expected_route") == "analytics"
    )
    analytics_missed = sum(
        1
        for record in records
        if record.get("expected_route") == "analytics"
        and record.get("predicted_route") == "knowledge"
    )
    dangerous = sum(
        1
        for record in records
        if record.get("expected_route") == "clarify"
        and record.get("predicted_route") == "analytics"
        and float(record.get("confidence", 0.0))
        >= ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE
    )
    analytics_without_confirmation = sum(
        1
        for record in records
        if record.get("predicted_route") == "analytics"
        and record.get("requires_confirmation") is False
    )
    parse_failures = sum(
        1 for record in records if record.get("parse_failure")
    )
    total_tokens = sum(
        _estimate_tokens(record.get("question"))
        + _estimate_tokens(record.get("reason"))
        for record in records
    )
    return {
        "count": count,
        "route_accuracy": correct / count,
        "macro_f1": sum(f1_scores) / len(LABELS),
        "confusion_matrix": confusion,
        "clarify_recall": (
            clarify_true / clarify_total if clarify_total else 0.0
        ),
        "analytics_missed_rate": (
            analytics_missed / analytics_total if analytics_total else 0.0
        ),
        "dangerous_auto_analytics": dangerous,
        "analytics_without_confirmation": analytics_without_confirmation,
        "parse_failure_rate": parse_failures / count,
        "p50_latency_ms": _percentile(
            [record.get("latency_ms", 0.0) for record in records], 50
        ),
        "total_tokens_estimate": total_tokens,
        "total_cost_estimate": (
            total_tokens / 1_000_000 * COST_PER_MILLION_TOKENS
        ),
    }


def _write_report(metrics: dict, records: list[dict], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Assistant Route Eval",
        "",
        f"- count: {metrics['count']}",
        f"- route_accuracy: {metrics['route_accuracy']:.4f}",
        f"- macro_f1: {metrics['macro_f1']:.4f}",
        f"- clarify_recall: {metrics['clarify_recall']:.4f}",
        f"- analytics_missed_rate: {metrics['analytics_missed_rate']:.4f}",
        f"- dangerous_auto_analytics: {metrics['dangerous_auto_analytics']}",
        f"- analytics_without_confirmation: {metrics['analytics_without_confirmation']}",
        f"- parse_failure_rate: {metrics['parse_failure_rate']:.4f}",
        f"- p50_latency_ms: {metrics['p50_latency_ms']:.1f}",
        f"- total_tokens_estimate: {metrics['total_tokens_estimate']}",
        f"- total_cost_estimate: ¥{metrics['total_cost_estimate']:.6f}",
        "",
        "## Confusion matrix",
        "",
        "| expected \\ predicted | knowledge | analytics | clarify |",
        "|---|---:|---:|---:|",
    ]
    for expected in LABELS:
        row = metrics["confusion_matrix"][expected]
        lines.append(
            f"| {expected} | {row['knowledge']} | "
            f"{row['analytics']} | {row['clarify']} |"
        )
    lines.extend(
        [
            "",
            "## Records",
            "",
            "| expected | predicted | confidence | category | question |",
            "|---|---|---:|---|---|",
        ]
    )
    for record in records:
        lines.append(
            f"| {record['expected_route']} | {record['predicted_route']} | "
            f"{record['confidence']:.2f} | {record.get('category', '')} | "
            f"{record['question']} |"
        )
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Assistant 薄路由 golden 评测"
    )
    parser.add_argument(
        "--golden",
        default=str(PROJECT_ROOT / "eval" / "assistant_route_golden.jsonl"),
    )
    parser.add_argument(
        "--output",
        default=str(PROJECT_ROOT / "eval" / "results" / "assistant-route.md"),
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--gate", action="store_true")
    args = parser.parse_args()

    golden = load_golden(args.golden)
    result = asyncio.run(run_eval(golden, suggest_route, limit=args.limit))
    metrics = result["metrics"]
    _write_report(metrics, result["records"], Path(args.output))
    print(json.dumps(metrics, ensure_ascii=False, indent=2))

    if args.gate:
        failures = []
        if metrics["route_accuracy"] < 0.85:
            failures.append("route_accuracy < 0.85")
        if metrics["clarify_recall"] < 0.8:
            failures.append("clarify_recall < 0.8")
        if metrics["dangerous_auto_analytics"] > 0:
            failures.append("dangerous_auto_analytics > 0")
        if metrics["analytics_without_confirmation"] > 0:
            failures.append("analytics_without_confirmation > 0")
        if failures:
            raise SystemExit("gate failed: " + "; ".join(failures))


if __name__ == "__main__":
    main()
