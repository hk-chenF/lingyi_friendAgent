"""上下文组装引擎（技术栈文档 §4.2）。

纯函数：输入（人设提示词 / 记忆快照 / 最近消息 / 用户消息），输出 messages 数组。
不碰数据库、不碰 LLM，保证可单测、可回放。

组装顺序（§4.2 管线）：
    人设提示词（版本化模板渲染结果）
    + 长期记忆（画像事实 / 故事正典 / 对话片段检索）
    + 会话摘要
    + 最近 N 轮原文
    + 用户当前消息
"""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(slots=True)
class MessageRef:
    """组装输入的最小消息形状；DB Message 或测试对象均可适配。"""

    role: str  # user | assistant
    content: str


def build_messages(
    *,
    system_prompt: str,
    user_address: str | None = None,
    profile_facts: Sequence[str] = (),
    story_hits: Sequence[str] = (),
    episodic_hits: Sequence[str] = (),
    summary: str | None = None,
    recent_messages: Sequence[MessageRef] = (),
    user_message: str,
) -> list[dict[str, str]]:
    """按 §4.2 管线组装发给 LLM 的 messages 数组。"""
    memory_blocks: list[str] = []
    if user_address:
        memory_blocks.append(f"用户的称呼：{user_address}")
    if profile_facts:
        facts = "\n".join(f"- {fact}" for fact in profile_facts)
        memory_blocks.append(f"关于用户的已知画像（按置信度筛选）：\n{facts}")
    if story_hits:
        stories = "\n".join(f"- {story}" for story in story_hits)
        memory_blocks.append(f"你记得的过往经历（真实发生过，按相关度唤起）：\n{stories}")
    if episodic_hits:
        hits = "\n".join(f"- {hit}" for hit in episodic_hits)
        memory_blocks.append(f"与当前话题相关的过往对话片段（按相似度检索）：\n{hits}")

    # 长期记忆与摘要并入 system，兼容所有厂商（部分厂商不保证多条 system 的顺序）
    system_parts = [system_prompt]
    if memory_blocks:
        system_parts.append("【长期记忆】\n" + "\n".join(memory_blocks))
    if summary:
        system_parts.append(f"【此前对话摘要】\n{summary}")

    messages = [{"role": "system", "content": "\n\n".join(system_parts)}]
    messages += [{"role": m.role, "content": m.content} for m in recent_messages]
    messages.append({"role": "user", "content": user_message})
    return messages
