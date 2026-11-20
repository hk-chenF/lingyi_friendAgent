"""会话与消息端点（技术栈文档 §4.2 / §4.6）。

POST /{id}/messages 是一期核心：SSE 流式对话管线 ——
    校验归属 → 组装上下文（人设 + L1/L2/L3/L4 记忆）→ 用户消息落库
    → LLMGateway.astream 流式回传 → 完整回复落库 → 提交异步后处理任务
    （滚动摘要 / 画像抽取 / 情景切片入库）。

会话生命周期（多端复用的 API，不只是 web）：
    DELETE /{id}        删除会话，及其产生的全部记忆（L2/L3 级联 + L4 显式清除）
    POST /{id}/archive  提炼归档：LLM 蒸馏「过程 + 结论」存入跨会话记忆后删除原文

SSE 事件协议（前端按此消费）：
    event=start  data={"message": MessageOut}            # 已落库的用户消息
    event=delta  data={"text": "…"}                      # 流式增量
    event=done   data={"message": MessageOut}            # 已落库的完整回复
    event=error  data={"detail": "…"}                    # 出错即终止
"""

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.api.deps import get_current_user_id, get_db
from app.core.context.builder import build_chat_context
from app.core.memory.archive import distill_and_archive, purge_conversation_memory
from app.db.session import SessionLocal
from app.jobs import background_runner
from app.jobs.tasks import (
    embed_conversation_round,
    extract_profile_facts,
    mark_invitation_responded,
    update_rolling_summary,
)
from app.llm.gateway import get_gateway
from app.models import Conversation, Message, Persona
from app.schemas import (
    ConversationArchiveOut,
    ConversationCreate,
    ConversationOut,
    MessageCreate,
    MessageOut,
    MessagePage,
)

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/conversations", tags=["conversations"])

_MESSAGE_PAGE_SIZE = 50


@router.get("", response_model=list[ConversationOut])
async def list_conversations(
    user_id: uuid.UUID = Depends(get_current_user_id),
    since: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> list[ConversationOut]:
    """会话列表（增量游标 since = ISO 时间）。"""
    query = select(Conversation).where(Conversation.user_id == user_id)
    if since is not None:
        query = query.where(Conversation.updated_at > _parse_cursor(since))
    rows = await db.scalars(query.order_by(Conversation.updated_at.desc()).limit(200))
    return [ConversationOut.model_validate(c) for c in rows]


@router.post("", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: ConversationCreate,
    user_id: uuid.UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> ConversationOut:
    if await db.get(Persona, body.persona_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "人设不存在")
    conversation = Conversation(user_id=user_id, persona_id=body.persona_id)
    db.add(conversation)
    await db.commit()
    return ConversationOut.model_validate(conversation)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> None:
    """删除会话：原文与由它产生的记忆一并消失（语义见模块 docstring）。"""
    conversation = await _get_owned_conversation(db, user_id, conversation_id)
    await purge_conversation_memory(db, conversation)  # L4 显式清除
    await db.delete(conversation)  # 消息 / 滚动摘要 / 逐轮切片随外键级联删除
    await db.commit()


@router.post("/{conversation_id}/archive", response_model=ConversationArchiveOut)
async def archive_conversation(
    conversation_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> ConversationArchiveOut:
    """提炼归档：蒸馏记忆入库后才删原文，失败时会话保持原样。"""
    conversation = await _get_owned_conversation(db, user_id, conversation_id)
    try:
        summary = await distill_and_archive(db, user_id=user_id, conversation=conversation)
    except RuntimeError as exc:  # embedding / LLM Key 未配置、模型空回复
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None
    except Exception as exc:
        logger.exception("archive_failed", conversation_id=str(conversation_id))
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"提炼归档失败：{exc}") from None
    return ConversationArchiveOut(conversation_id=conversation_id, summary=summary)


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(
    conversation_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> ConversationOut:
    conversation = await _get_owned_conversation(db, user_id, conversation_id)
    return ConversationOut.model_validate(conversation)


@router.get("/{conversation_id}/messages", response_model=MessagePage)
async def list_messages(
    conversation_id: uuid.UUID,
    since: str | None = None,
    user_id: uuid.UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> MessagePage:
    """增量拉取消息（多端同步，游标 = 消息 updated_at）。"""
    await _get_owned_conversation(db, user_id, conversation_id)
    query = select(Message).where(Message.conversation_id == conversation_id)
    if since is not None:
        query = query.where(Message.updated_at > _parse_cursor(since))
    rows = (
        await db.scalars(query.order_by(Message.created_at.asc()).limit(_MESSAGE_PAGE_SIZE + 1))
    ).all()
    has_more = len(rows) > _MESSAGE_PAGE_SIZE
    items = [MessageOut.model_validate(m) for m in rows[:_MESSAGE_PAGE_SIZE]]
    return MessagePage(items=items, has_more=has_more)


@router.post("/{conversation_id}/messages")
async def send_message(
    conversation_id: uuid.UUID,
    body: MessageCreate,
    user_id: uuid.UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> EventSourceResponse:
    """发送消息，SSE 流式返回（§4.2 对话管线，事件协议见模块 docstring）。"""
    conversation = await _get_owned_conversation(db, user_id, conversation_id)
    persona = await db.get(Persona, conversation.persona_id)
    assert persona is not None  # 外键 RESTRICT 保证存在

    # ── 模型解析与上下文组装都放在开流之前：错误走标准 4xx 而不是流内 error ──
    gateway = get_gateway()
    try:
        model = gateway.resolve_model(body.model)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    except RuntimeError as exc:  # 未配置任何厂商 Key
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None

    context = await build_chat_context(
        db,
        user_id=user_id,
        conversation=conversation,
        persona=persona,
        user_message=body.content,
    )

    # ── 用户消息先落库（拿到 id / 游标），再开流 ──
    user_msg = Message(conversation_id=conversation_id, role="user", content=body.content)
    db.add(user_msg)
    conversation.last_message_at = datetime.now(UTC)
    if not conversation.title:  # 首条消息截前 24 字作标题
        conversation.title = body.content[:24]
    # 用户回复了主动呼唤 → pending 置 responded，会话转普通对话（方案文档 §1.5）
    await mark_invitation_responded(db, conversation_id)
    await db.commit()
    await db.refresh(user_msg)
    user_out = MessageOut.model_validate(user_msg)

    async def stream() -> AsyncIterator[dict[str, str]]:
        yield _sse("start", {"message": user_out.model_dump(mode="json")})
        parts: list[str] = []
        try:
            async for delta in gateway.astream(
                context.messages,
                model=model,
                user_id=user_id,
                conversation_id=conversation_id,
            ):
                if delta:
                    parts.append(delta)
                    yield _sse("delta", {"text": delta})
        except Exception as exc:
            logger.exception("chat_stream_failed", conversation_id=str(conversation_id))
            yield _sse("error", {"detail": f"生成回复失败：{exc}"})
            return  # 出错即终止流；半截内容不落库

        content = "".join(parts).strip()
        if not content:
            yield _sse("error", {"detail": "模型返回了空回复，请重试"})
            return

        # ── 完整回复落库 + 会话元数据更新（流内用独立会话，不依赖请求作用域）──
        async with SessionLocal() as db2:
            assistant_msg = Message(
                conversation_id=conversation_id, role="assistant", content=content
            )
            db2.add(assistant_msg)
            conv = await db2.get(Conversation, conversation_id)
            if conv is not None:
                conv.last_message_at = datetime.now(UTC)
            await db2.commit()
            await db2.refresh(assistant_msg)
            assistant_out = MessageOut.model_validate(assistant_msg).model_dump(mode="json")

            # ── 异步后处理（§4.2：不阻塞流式响应；幂等，丢了下轮会再触发）──
            background_runner.submit(
                lambda: update_rolling_summary(conversation_id),
                name="rolling_summary",
            )
            background_runner.submit(
                lambda: extract_profile_facts(conversation_id, user_id, user_msg.id),
                name="memory_extraction",
            )
            background_runner.submit(
                lambda: embed_conversation_round(
                    user_id, conversation_id, user_msg.id, assistant_msg.id
                ),
                name="episodic_embedding",
            )

        yield _sse("done", {"message": assistant_out})

    return EventSourceResponse(stream())


def _sse(event: str, payload: dict[str, object]) -> dict[str, str]:
    return {"event": event, "data": json.dumps(payload, ensure_ascii=False)}


async def _get_owned_conversation(
    db: AsyncSession, user_id: uuid.UUID, conversation_id: uuid.UUID
) -> Conversation:
    conversation = await db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user_id
        )
    )
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "会话不存在")
    return conversation


def _parse_cursor(since: str) -> datetime:
    try:
        cursor = datetime.fromisoformat(since)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "since 游标必须是 ISO 8601 时间") from None
    # 前端传回的可能是无时区 ISO 串；统一按 UTC 处理，避免与 PG aware 比较报错
    return cursor if cursor.tzinfo else cursor.replace(tzinfo=UTC)
