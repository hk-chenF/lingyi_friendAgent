"""L3 情景记忆切片入库（技术栈文档 §4.3）。

回复完成后异步执行：把这轮对话（用户 + 伴侣回复）向量化写入
embeddings 表，供后续对话做相似度检索。embedding 未配置时静默跳过。
"""

import uuid

import structlog

from app.core.context.assembler import MessageRef
from app.core.memory.episodic import PgVectorEpisodicMemory
from app.db.session import SessionLocal
from app.llm.embeddings import get_embedder
from app.models import Message

logger = structlog.get_logger(__name__)


async def embed_conversation_round(
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    user_message_id: uuid.UUID,
    assistant_message_id: uuid.UUID,
) -> None:
    try:
        embedder = get_embedder()
    except RuntimeError:
        return  # embedding 配置错误已在 builder 侧告警过，这里静默跳过
    if not embedder.available:
        return

    async with SessionLocal() as db:
        user_msg = await db.get(Message, user_message_id)
        assistant_msg = await db.get(Message, assistant_message_id)
        if user_msg is None or assistant_msg is None:
            return
        stored = await PgVectorEpisodicMemory(db, embedder).remember_round(
            user_id=user_id,
            conversation_id=conversation_id,
            user_msg=MessageRef(role="user", content=user_msg.content),
            assistant_msg=MessageRef(role="assistant", content=assistant_msg.content),
            source_message_id=user_message_id,
        )
        if stored:
            await db.commit()
            logger.info(
                "episodic_round_embedded",
                conversation_id=str(conversation_id),
                message_id=str(user_message_id),
            )
