"""共享 SSE 原语：事件编码与输入拒绝事件。"""

import json
from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID


def _json_default(value):
    """把数据库/图状态里常见的非 JSON 类型转成 JSON 原生值。"""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(
        f"Object of type {type(value).__name__} is not JSON serializable"
    )


def sse(payload: dict) -> str:
    """把一个事件编码成 SSE data 帧。"""
    return (
        f"data: {json.dumps(payload, ensure_ascii=False, default=_json_default)}\n\n"
    )


def _refusal_events(message: str):
    """把输入拒绝包装成与正常流一致的 token + done 事件。"""

    async def events():
        yield sse({"type": "token", "text": message})
        yield sse({"type": "done", "sources": []})

    return events()
