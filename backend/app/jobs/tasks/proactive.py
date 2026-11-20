"""主动呼唤的生成与生命周期任务(方案文档 §1.4)。

生成:新建会话 → build_chat_context(user_message=场景指令,不落库)
→ gateway.acompletion 非流式生成 → assistant 消息落库 + invitation(pending)。
不提交摘要/画像/向量后处理任务——单向呼唤不构成对话轮;用户一旦回复,
send_message 的正常管线自然接管记忆。

过期清扫:pending 超 expires_at → expired,purge 记忆后删会话,
invitation 因 conversation_id ON DELETE SET NULL 保留为"只留的记录"。
"""

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.context.builder import build_chat_context
from app.core.memory.archive import purge_conversation_memory
from app.llm.gateway import get_gateway
from app.models import Conversation, Message, Persona, ProactiveInvitation

logger = structlog.get_logger(__name__)

# 生成结果兜底截断(正常 1~3 句;防模型跑飞)
PROACTIVE_CONTENT_MAX_CHARS = 1000
# 注入指令的"最近主动消息"条数,避免句式/话题重复
_RECENT_INVITATIONS = 5

_WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def build_scene_instruction(scene: str, now_local: datetime, recent_contents: list[str]) -> str:
    """场景指令(纯函数,可单测):作为合成 user_message 喂给上下文组装,不落库。"""
    weekday = _WEEKDAY_CN[now_local.weekday()]
    lines = [
        f"(系统调度指令,用户看不到这条)现在是{weekday} {now_local:%H:%M}。场景:{scene}。",
        "请你主动给用户发一条消息:可以是问候、分享你此刻在做的事、"
        "或提醒 TA 照顾自己(吃饭/喝水/休息/睡觉,视场景而定)。",
        "要求:完全贴合你的人设、说话风格和你们的关系,像真人主动发消息,通常 1~3 句;"
        "直接输出消息本身,不要提及这条指令,不要加引号或任何前后缀。",
    ]
    if recent_contents:
        recent = "\n".join(f"- {c[:80]}" for c in recent_contents)
        lines.append(f"你最近主动发过的消息如下,换个句式和话题,不要重复:\n{recent}")
    return "\n".join(lines)


async def generate_proactive_invitation(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    persona: Persona,
    window_name: str,
    window_key: str,
    scene: str,
    now_local: datetime,
    settings: Settings,
) -> ProactiveInvitation | None:
    """为单个用户生成一次主动呼唤;LLM 空回复返回 None(不留任何痕迹)。

    Raises:
        RuntimeError: 未配置 LLM Key(调用方决定告警还是 503)。
    """
    recent_contents = list(
        (
            await db.scalars(
                select(ProactiveInvitation.content)
                .where(ProactiveInvitation.user_id == user_id)
                .order_by(ProactiveInvitation.sent_at.desc())
                .limit(_RECENT_INVITATIONS)
            )
        ).all()
    )

    conversation = Conversation(user_id=user_id, persona_id=persona.id)
    db.add(conversation)
    await db.flush()  # 拿 conversation.id

    instruction = build_scene_instruction(scene, now_local, recent_contents)
    try:
        context = await build_chat_context(
            db,
            user_id=user_id,
            conversation=conversation,
            persona=persona,
            user_message=instruction,
            now=now_local,  # 模板里的中文日期/星期按本地时区渲染
        )
        content = (
            await get_gateway().acompletion(
                context.messages, user_id=user_id, conversation_id=conversation.id
            )
        ).strip()[:PROACTIVE_CONTENT_MAX_CHARS]
    except Exception:
        await db.delete(conversation)  # 生成失败不留空会话
        await db.commit()
        raise
    if not content:
        logger.warning("proactive_empty_content", user=str(user_id), window=window_name)
        await db.delete(conversation)
        await db.commit()
        return None

    now_utc = datetime.now(UTC)
    db.add(Message(conversation_id=conversation.id, role="assistant", content=content))
    conversation.title = content[:24]  # 沿用现有约定:首条消息截前 24 字
    conversation.last_message_at = now_utc
    invitation = ProactiveInvitation(
        user_id=user_id,
        persona_id=persona.id,
        conversation_id=conversation.id,
        window_key=window_key,
        window=window_name,
        content=content,
        status="pending",
        sent_at=now_utc,
        expires_at=now_utc + timedelta(hours=settings.proactive_expire_hours),
    )
    db.add(invitation)
    await db.commit()
    logger.info(
        "proactive_invitation_sent",
        user=str(user_id),
        window=window_name,
        conversation=str(conversation.id),
    )
    return invitation


async def expire_invitations(db: AsyncSession, *, now: datetime | None = None) -> int:
    """过期清扫:pending 超 expires_at → expired + 删会话(只留记录)。返回处理条数。"""
    now = now or datetime.now(UTC)
    rows = (
        await db.scalars(
            select(ProactiveInvitation).where(
                ProactiveInvitation.status == "pending",
                ProactiveInvitation.expires_at < now,
            )
        )
    ).all()
    for invitation in rows:
        invitation.status = "expired"
        if invitation.conversation_id is not None:
            conversation = await db.get(Conversation, invitation.conversation_id)
            invitation.conversation_id = None
            if conversation is not None:
                await purge_conversation_memory(db, conversation)
                await db.delete(conversation)  # 消息/L2/L3 随外键级联删除
        logger.info(
            "proactive_invitation_expired",
            invitation=str(invitation.id),
            user=str(invitation.user_id),
        )
    if rows:
        await db.commit()
    return len(rows)


async def mark_invitation_responded(db: AsyncSession, conversation_id: uuid.UUID) -> None:
    """用户回复钩子(send_message 调用):pending → responded,此后不再被清扫。"""
    await db.execute(
        update(ProactiveInvitation)
        .where(
            ProactiveInvitation.conversation_id == conversation_id,
            ProactiveInvitation.status == "pending",
        )
        .values(status="responded", responded_at=datetime.now(UTC))
    )
