"""DB 感知的上下文组装编排（技术栈文档 §4.2 对话管线的上半段）。

assembler 是纯函数；本模块负责把数据库 / 各层记忆 / 提示词模板取出来，
喂给 assembler。一次组装 = 一次「AI 伴侣此刻知道什么」的完整快照：

    人设提示词（prompt_versions 已发布版本，DB 缺行回退内置常量）
    + L4 画像事实（按置信度 Top-K，含称呼）
    + L3 故事正典（人设过往经历 / 与用户的共同经历，conversation_id IS NULL）
    + L3 情景记忆（当前消息向量检索相关历史片段）
    + L2 会话滚动摘要
    + L1 最近 N 轮原文
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context.assembler import build_messages
from app.core.memory import (
    DbProfileProvider,
    DbSummaryProvider,
    DbWorkingMemory,
    PgVectorEpisodicMemory,
)
from app.core.prompts.engine import render_template
from app.core.prompts.templates import (
    CHAT_SYSTEM_TEMPLATE_NAME,
    CHAT_SYSTEM_TEMPLATE_V1,
)
from app.llm.embeddings import get_embedder
from app.models import Conversation, MemoryFact, Persona, PromptTemplate, PromptVersion

logger = structlog.get_logger(__name__)

# 记忆注入配额（一期经验值；过大挤占上下文，过小记不住事）
PROFILE_FACTS_TOP_K = 8
STORY_TOP_K = 2  # 故事正典（与对话片段分开配额，互不挤占）
EPISODIC_TOP_K = 3
RECENT_MESSAGES = 20  # L1：最近 20 条消息（≈10 轮）


@dataclass(slots=True)
class ChatContext:
    messages: list[dict[str, str]]
    user_address: str | None  # 暴露给端点 / 任务复用


async def load_chat_system_prompt(db: AsyncSession) -> str:
    """取已发布的最新版本；无 DB 行（种子未跑）时回退内置模板。"""
    content = await db.scalar(
        select(PromptVersion.content)
        .join(PromptTemplate, PromptVersion.template_id == PromptTemplate.id)
        .where(
            PromptTemplate.name == CHAT_SYSTEM_TEMPLATE_NAME,
            PromptVersion.is_published.is_(True),
        )
        .order_by(PromptVersion.version.desc())
        .limit(1)
    )
    if content is None:
        logger.warning("chat_system_template_missing_fallback_builtin")
        return CHAT_SYSTEM_TEMPLATE_V1
    return content


async def build_chat_context(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation: Conversation,
    persona: Persona,
    user_message: str,
    now: datetime | None = None,
) -> ChatContext:
    """§4.2 管线上半段：产出直接可发给 LLMGateway 的 messages。"""
    now = now or datetime.now(UTC)

    # ── L4 画像：称呼单独取（提示词渲染变量），其余事实按置信度 Top-K ──
    address = await db.scalar(
        select(MemoryFact.content)
        .where(
            MemoryFact.user_id == user_id,
            MemoryFact.fact_type == "address",
            MemoryFact.is_active.is_(True),
        )
        .order_by(MemoryFact.confidence.desc())
        .limit(1)
    )
    facts = await DbProfileProvider(db).top_facts(user_id, PROFILE_FACTS_TOP_K + 1)
    if address:  # 称呼已在模板变量里，事实列表不再重复
        facts = [fact for fact in facts if fact != address]

    # ── 提示词渲染（人设变量 + 称呼 + 日期）──
    system_prompt = render_template(
        await load_chat_system_prompt(db),
        {
            "persona_name": persona.name,
            "persona_setting": persona.setting,
            "persona_voice": persona.voice or "自然、真诚，像熟悉的朋友。",
            "user_address": address,
            "current_date": _format_date_cn(now),
        },
    )

    # ── L3 检索（故事正典 + 对话片段；embedding 未配置时优雅降级为空）──
    try:
        embedder = get_embedder()
    except RuntimeError:
        logger.warning("embedder_unavailable_l3_disabled")
        embedder = None
    retrieved = await PgVectorEpisodicMemory(db, embedder).retrieve(
        user_message,
        user_id,
        story_limit=STORY_TOP_K,
        dialogue_limit=EPISODIC_TOP_K,
        exclude_conversation_id=conversation.id,
    )

    messages = build_messages(
        system_prompt=system_prompt,
        user_address=address,
        profile_facts=facts[:PROFILE_FACTS_TOP_K],
        story_hits=retrieved.story_hits,
        episodic_hits=retrieved.dialogue_hits,
        summary=await DbSummaryProvider(db).get_summary(conversation.id),
        recent_messages=await DbWorkingMemory(db).recent_messages(
            conversation.id, RECENT_MESSAGES
        ),
        user_message=user_message,
    )
    return ChatContext(messages=messages, user_address=address)


def _format_date_cn(now: datetime) -> str:
    weekdays = ["一", "二", "三", "四", "五", "六", "日"]
    return f"{now.year}年{now.month}月{now.day}日 星期{weekdays[now.weekday()]}"
