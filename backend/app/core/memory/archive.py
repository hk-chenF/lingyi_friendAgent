"""会话提炼归档（用户手动触发的记忆压缩，技术栈文档 §4.3 的落地入口）。

归档语义：LLM 把整段对话蒸馏成「基本过程 + 结论」的归档记忆，以 L3 情景
切片入库（conversation_id 置空 → 跨会话可检索，且不随原文级联删除），
然后删除原会话。原文（L1 消息 / L2 滚动摘要 / 逐轮 L3 切片）随会话
级联消失，L4 画像事实保留——「归档保留记忆」与「删除不保留」的差异
就在这里。

与 rolling_summary 的分工：滚动摘要服务当前会话内的上下文补充；归档
记忆服务跨会话的话题召回（builder 的 L3 检索按 user 范围、排除当前会话）。
"""

import uuid

import structlog
from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.embeddings import get_embedder
from app.llm.gateway import get_gateway
from app.models import Conversation, Embedding, MemoryFact, Message

logger = structlog.get_logger(__name__)

# 归档记忆长度上限（提示词约定 300 字；代码侧按 2 倍兜底截断，同滚动摘要）
ARCHIVE_SUMMARY_MAX_CHARS = 300

_ARCHIVE_PROMPT = """\
你是对话归档器。这段对话即将被归档：原文会被删除，只保留你写的归档记忆，\
供 AI 伴侣将来在用户提起相关话题时回忆起这段经历。
要求：
- 不超过 300 字
- 用第三人称客观陈述（以「用户」开头），写成一段连贯的话
- 保留：这段对话的基本过程（怎么聊起来的、聊了什么）、结论与结果、\
情绪氛围、重要的约定 / 决定 / 未了结的话题
- 不要逐条罗列消息，不要输出任何前后缀说明

【对话记录】
{transcript}"""


def format_transcript(messages: list[Message]) -> str:
    """消息列表 → 带说话者标签的纯文本记录（与滚动摘要同款格式）。"""
    role_names = {"user": "用户", "assistant": "伴侣"}
    return "\n".join(f"{role_names.get(m.role, m.role)}：{m.content}" for m in messages)


def build_archive_prompt(messages: list[Message]) -> str:
    return _ARCHIVE_PROMPT.format(transcript=format_transcript(messages))


async def distill_and_archive(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation: Conversation,
) -> str | None:
    """提炼归档一条会话；空会话直接删除并返回 None。

    LLM 蒸馏与向量化都成功后才动库（失败时会话保持原样）；归档记忆
    入库与删除原文在同一个事务里提交。

    Raises:
        RuntimeError: embedding 未配置（归档记忆无处安放）、未配置 LLM
            Key、或模型返回了空归档记忆。
    """
    messages = list(
        (
            await db.scalars(
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.created_at.asc())
            )
        ).all()
    )
    if not messages:  # 空会话没什么可提炼：直接删除，不视为错误（也无需向量）
        await db.delete(conversation)
        await db.commit()
        return None

    embedder = get_embedder()
    if not embedder.available:
        raise RuntimeError(
            "归档需要向量记忆支持，但未配置 embedding 厂商 Key"
            "（请在根目录 .env 填写 ZHIPU_API_KEY 或 DASHSCOPE_API_KEY）"
        )

    summary = (
        await get_gateway().acompletion(
            [{"role": "user", "content": build_archive_prompt(messages)}],
            user_id=user_id,
            conversation_id=conversation.id,
        )
    ).strip()[: ARCHIVE_SUMMARY_MAX_CHARS * 2]
    if not summary:
        raise RuntimeError("模型返回了空的归档记忆，会话未做任何改动")

    # 归档记忆作为 L3 切片入库：conversation_id 置空 → 跨会话检索、不随原文删除
    chunk = f"【归档记忆】{summary}"
    vectors = await embedder.embed([chunk])
    if not vectors:
        raise RuntimeError("归档记忆向量化失败，会话未做任何改动")
    await db.execute(
        insert(Embedding).values(
            user_id=user_id,
            conversation_id=None,
            source_message_id=None,
            chunk=chunk,
            embedding=vectors[0],
        )
    )

    # L4 画像事实保留（归档的目的是留住记忆）；其余随会话级联删除
    await db.delete(conversation)
    await db.commit()
    logger.info(
        "conversation_archived",
        conversation_id=str(conversation.id),
        user_id=str(user_id),
        messages=len(messages),
    )
    return summary


async def purge_conversation_memory(
    db: AsyncSession, conversation: Conversation
) -> None:
    """删除会话前的记忆清除（「删除 = 记忆也消失」语义）。

    L2 摘要 / L3 逐轮切片由外键随会话级联删除；L4 事实的外键是
    SET NULL，必须显式删掉源自本会话的行，否则画像里会留下无源记忆。

    已知简版局限：事实被后续会话重复提及时仍指向首次来源（见
    memory_extraction 的合并策略），删除首次来源会话会连带删掉该事实。
    """
    await db.execute(
        delete(MemoryFact).where(
            MemoryFact.source_message_id.in_(
                select(Message.id).where(
                    Message.conversation_id == conversation.id
                )
            )
        )
    )
