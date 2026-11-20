"""提炼归档纯函数测试：转写格式 + 归档提示词组装。"""

from app.core.memory.archive import (
    ARCHIVE_SUMMARY_MAX_CHARS,
    build_archive_prompt,
    format_transcript,
)
from app.models import Message


def _msg(role: str, content: str) -> Message:
    return Message(role=role, content=content)


def test_format_transcript_labels_roles() -> None:
    transcript = format_transcript(
        [_msg("user", "我下周要考试"), _msg("assistant", "加油呀，早点休息")]
    )
    assert transcript == "用户：我下周要考试\n伴侣：加油呀，早点休息"


def test_format_transcript_unknown_role_falls_back() -> None:
    assert format_transcript([_msg("system", "占位")]) == "system：占位"


def test_build_archive_prompt_embeds_transcript() -> None:
    prompt = build_archive_prompt([_msg("user", "我养了只猫叫芝麻")])
    assert "我养了只猫叫芝麻" in prompt
    assert "【对话记录】" in prompt
    assert "归档" in prompt  # 交代用途：原文将删除，只留这份记忆


def test_archive_prompt_declares_length_limit() -> None:
    prompt = build_archive_prompt([_msg("user", "hi")])
    assert str(ARCHIVE_SUMMARY_MAX_CHARS) in prompt
