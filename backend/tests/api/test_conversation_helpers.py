"""对话端点辅助函数测试：SSE 序列化 + 增量游标解析。"""

import json
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from app.api.v1.endpoints.conversations import _parse_cursor, _sse


def test_sse_serializes_event_and_json_payload() -> None:
    event = _sse("delta", {"text": "你好"})
    assert event["event"] == "delta"
    assert json.loads(event["data"]) == {"text": "你好"}


def test_sse_keeps_chinese_unescaped() -> None:
    event = _sse("error", {"detail": "生成回复失败"})
    assert "生成回复失败" in event["data"]  # ensure_ascii=False，前端可直接读


def test_parse_cursor_accepts_iso_with_tz() -> None:
    cursor = _parse_cursor("2026-11-05T10:00:00+08:00")
    assert cursor.tzinfo is not None


def test_parse_cursor_naive_becomes_utc() -> None:
    cursor = _parse_cursor("2026-11-05T10:00:00")
    assert cursor.tzinfo is UTC
    assert cursor == datetime(2026, 11, 5, 10, 0, tzinfo=UTC)


def test_parse_cursor_rejects_garbage() -> None:
    with pytest.raises(HTTPException) as exc_info:
        _parse_cursor("not-a-date")
    assert exc_info.value.status_code == 400
