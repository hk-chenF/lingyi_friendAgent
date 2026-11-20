"""提示词渲染测试（§4.4：确定性渲染）。"""

import pytest
from jinja2 import UndefinedError

from app.core.prompts import render_template


def test_render_injects_variables() -> None:
    out = render_template(
        "你好，{{ user_address }}！今天是{{ date }}。", {"user_address": "阿明", "date": "周一"}
    )
    assert out == "你好，阿明！今天是周一。"


def test_missing_variable_raises() -> None:
    with pytest.raises(UndefinedError):
        render_template("{{ missing }}", {})


def test_builtin_chat_system_template_renders_with_all_vars() -> None:
    """内置系统提示词 v1：全部变量齐时必须可渲染（StrictUndefined 兜底）。"""
    from app.core.prompts.templates import (
        CHAT_SYSTEM_TEMPLATE_V1,
        CHAT_SYSTEM_TEMPLATE_VARIABLES,
    )

    variables = {
        "persona_name": "小满",
        "persona_setting": "美院学生，温柔细腻。",
        "persona_voice": "软语气词多。",
        "user_address": "阿明",
        "current_date": "2026年11月5日 星期四",
    }
    assert set(variables) == set(CHAT_SYSTEM_TEMPLATE_VARIABLES)
    out = render_template(CHAT_SYSTEM_TEMPLATE_V1, variables)
    assert "小满" in out
    assert "阿明" in out
    assert "美院学生" in out
    assert "2026年11月5日" in out


def test_builtin_chat_system_template_without_address() -> None:
    """无称呼分支：user_address 为空时走「自然询问」分支而不是报错。"""
    from app.core.prompts.templates import CHAT_SYSTEM_TEMPLATE_V1

    out = render_template(
        CHAT_SYSTEM_TEMPLATE_V1,
        {
            "persona_name": "阿哲",
            "persona_setting": "独立游戏开发者。",
            "persona_voice": "短句为主。",
            "user_address": "",
            "current_date": "2026年11月5日 星期四",
        },
    )
    assert "阿哲" in out
    assert "自然地问一次" in out
