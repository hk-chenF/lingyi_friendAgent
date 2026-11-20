"""L2 会话滚动摘要（技术栈文档 §4.3）。

每轮回复后异步执行：旧摘要 + 未摘要的新消息 → LLM 压缩 → upsert
memory_summaries（每会话一条）。触发策略见 _should_summarize。
"""

import uuid
from datetime import datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import SessionLocal
from app.llm.gateway import get_gateway
from app.models import MemorySummary, Message

logger = structlog.get_logger(__name__)

# 触发阈值：首次生成要攒够 8 条新消息；已有摘要后每 4 条增量更新一次
_FIRST_SUMMARY_MESSAGES = 8
_UPDATE_EVERY_MESSAGES = 4
_SUMMARY_MAX_CHARS = 400

_SUMMARY_PROMPT = """\
你是对话摘要器。把【旧摘要】和【新消息】合并成一份新的滚动摘要，\
供 AI 伴侣在后续对话中回忆这段关系使用。
要求：
- 不超过 400 字
- 保留：用户的情况与经历、双方聊过的重要话题、情绪氛围、约定或承诺、未聊完的话题
- 用第三人称客观陈述（如「用户提到…」），不要逐条罗列消息
只输出摘要正文，不要任何前后缀说明。

【旧摘要】
{old_summary}

【新消息】
{messages}"""


async def update_rolling_summary(conversation_id: uuid.UUID) -> None:
    async with SessionLocal() as db:
        summary = await db.scalar(
            select(MemorySummary).where(MemorySummary.conversation_id == conversation_id)
        )
        since = summary.summarized_until if summary else None
        new_messages = await _load_new_messages(db, conversation_id, since)

        if not _should_summarize(summary, new_messages):
            return

        prompt = _SUMMARY_PROMPT.format(
            old_summary=summary.content if summary else "（无，这是首次摘要）",
            messages=_format_messages(new_messages),
        )
        content = await get_gateway().acompletion(
            [{"role": "user", "content": prompt}],
            conversation_id=conversation_id,
        )
        content = content.strip()[: _SUMMARY_MAX_CHARS * 2]  # 防超长兜底
        if not content:
            logger.warning("rolling_summary_empty", conversation_id=str(conversation_id))
            return

        if summary is None:
            summary = MemorySummary(conversation_id=conversation_id, content=content)
            db.add(summary)
        else:
            summary.content = content
        summary.summarized_until = new_messages[-1].created_at
        summary.token_count = len(content)
        await db.commit()
        logger.info(
            "rolling_summary_updated",
            conversation_id=str(conversation_id),
            summarized_messages=len(new_messages),
        )


def _should_summarize(summary: MemorySummary | None, new_messages: list[Message]) -> bool:
    if not new_messages:
        return False
    threshold = _UPDATE_EVERY_MESSAGES if summary else _FIRST_SUMMARY_MESSAGES
    return len(new_messages) >= threshold


async def _load_new_messages(
    db: AsyncSession, conversation_id: uuid.UUID, since: datetime | None
) -> list[Message]:
    query = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc())
    )
    if since is not None:
        query = query.where(Message.created_at > since)
    return list((await db.scalars(query)).all())


def _format_messages(messages: list[Message]) -> str:
    role_names = {"user": "用户", "assistant": "伴侣"}
    return "\n".join(f"{role_names.get(m.role, m.role)}：{m.content}" for m in messages)
