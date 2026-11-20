"""L3 情景记忆：pgvector 向量检索（技术栈文档 §4.3）。

embeddings 表里存两类切片，靠 conversation_id 天然分层、互不污染：
  - 对话片段：每轮对话（用户 + 伴侣回复）一个切片，conversation_id 非空；
  - 故事正典：人设的过往经历 / 与用户的共同经历，种子脚本写入，
    conversation_id 为 NULL——对话检索的 != 条件天然排除 NULL 行，
    也不挂在任何会话下，不会被会话删除级联清掉。

检索语义：cosine distance（越小越相似，distance = 1 - similarity），
双路阈值独立（故事是叙事文本，与提问措辞差异更大，阈值放宽）。
"""

import uuid
from dataclasses import dataclass

import structlog
from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context.assembler import MessageRef
from app.llm.embeddings import EmbeddingGateway
from app.models import Embedding

logger = structlog.get_logger(__name__)

# cosine distance 阈值：超过（相似度低于 ~0.45）的片段视为不相关，不注入
SEARCH_MAX_DISTANCE = 0.55
# 故事正典阈值：提问与叙事文本的措辞差异更大，比对话片段放宽
# （发现故事唤不起来先调这里，答非所问再收紧）
STORY_MAX_DISTANCE = 0.62


@dataclass(slots=True)
class RetrievalResult:
    """一次检索的双路结果：故事正典 + 对话片段（各占各的配额）。"""

    story_hits: list[str]
    dialogue_hits: list[str]


def build_round_chunk(user_msg: MessageRef, assistant_msg: MessageRef) -> str:
    """一轮对话 → 向量切片文本（带说话者标签，检索召回更准）。"""
    return f"用户：{user_msg.content}\n伴侣：{assistant_msg.content}"


class PgVectorEpisodicMemory:
    def __init__(self, session: AsyncSession, embedder: EmbeddingGateway | None) -> None:
        self._session = session
        self._embedder = embedder

    async def retrieve(
        self,
        query: str,
        user_id: uuid.UUID,
        *,
        story_limit: int = 2,
        dialogue_limit: int = 3,
        exclude_conversation_id: uuid.UUID | None = None,
    ) -> RetrievalResult:
        """当前消息一次向量化、双路检索（省一次 embedding 调用）。

        - 故事正典：conversation_id IS NULL 的行，STORY_MAX_DISTANCE 阈值；
        - 对话片段：排除当前会话（近期原文已由 L1 工作记忆覆盖，避免重复）。
        未配置 embedding 时双路皆空。
        """
        if self._embedder is None or not query.strip():
            return RetrievalResult([], [])
        vectors = await self._embedder.embed([query])
        if not vectors:
            return RetrievalResult([], [])
        distance = Embedding.embedding.cosine_distance(vectors[0])

        story_rows = await self._session.execute(
            select(Embedding.chunk)
            .where(
                Embedding.user_id == user_id,
                Embedding.conversation_id.is_(None),
                distance < STORY_MAX_DISTANCE,
            )
            .order_by(distance)
            .limit(story_limit)
        )
        story_hits = [row.chunk for row in story_rows.all()]

        dialogue_conditions = [
            Embedding.user_id == user_id,
            Embedding.conversation_id.isnot(None),
            distance < SEARCH_MAX_DISTANCE,
        ]
        if exclude_conversation_id is not None:
            dialogue_conditions.append(Embedding.conversation_id != exclude_conversation_id)
        dialogue_rows = await self._session.execute(
            select(Embedding.chunk)
            .where(*dialogue_conditions)
            .order_by(distance)
            .limit(dialogue_limit)
        )
        dialogue_hits = [row.chunk for row in dialogue_rows.all()]
        return RetrievalResult(story_hits=story_hits, dialogue_hits=dialogue_hits)

    async def remember_round(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        user_msg: MessageRef,
        assistant_msg: MessageRef,
        source_message_id: uuid.UUID,
    ) -> bool:
        """一轮对话切片入库（后台任务调用）；幂等：同 source 已存在则跳过。"""
        if self._embedder is None:
            return False
        exists = await self._session.scalar(
            select(Embedding.id).where(Embedding.source_message_id == source_message_id)
        )
        if exists is not None:
            return False
        chunk = build_round_chunk(user_msg, assistant_msg)
        if not chunk.strip():
            return False
        vectors = await self._embedder.embed([chunk])
        if not vectors:
            return False
        await self._session.execute(
            insert(Embedding).values(
                user_id=user_id,
                conversation_id=conversation_id,
                source_message_id=source_message_id,
                chunk=chunk,
                embedding=vectors[0],
            )
        )
        return True

    async def replace_stories(
        self,
        *,
        user_id: uuid.UUID,
        entries: list[str],
    ) -> int:
        """故事正典全量替换（种子脚本调用）：先删该用户旧故事行，再向量化插入。

        种子文件是唯一正典，重跑即覆盖；对话片段行（conversation_id 非空）
        不受影响。返回写入条数（embedding 不可用时为 0，且不删旧行）。
        """
        if self._embedder is None or not self._embedder.available or not entries:
            return 0
        vectors = await self._embedder.embed(entries)
        if len(vectors) != len(entries):
            return 0
        await self._session.execute(
            delete(Embedding).where(
                Embedding.user_id == user_id,
                Embedding.conversation_id.is_(None),
            )
        )
        await self._session.execute(
            insert(Embedding),
            [
                {
                    "user_id": user_id,
                    "conversation_id": None,
                    "source_message_id": None,
                    "chunk": chunk,
                    "embedding": vector,
                }
                for chunk, vector in zip(entries, vectors, strict=True)
            ],
        )
        return len(entries)
