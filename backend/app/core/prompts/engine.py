"""提示词渲染引擎（技术栈文档 §4.4）。

模板内容存 DB（prompt_versions，带版本号），渲染是确定性代码：
Jinja2 变量注入，StrictUndefined 保证缺变量立刻报错，不做运行时魔法。
二期接入 Langfuse Prompt Management 时存储迁移、渲染逻辑不变（§4.4）。
"""

from typing import Any

from jinja2 import Environment, StrictUndefined

_environment = Environment(
    undefined=StrictUndefined,
    keep_trailing_newline=True,
    autoescape=False,  # 输出是 LLM 提示词而非 HTML
)


def render_template(template: str, variables: dict[str, Any]) -> str:
    """渲染提示词模板；缺变量时抛 jinja2.UndefinedError。"""
    return _environment.from_string(template).render(**variables)
