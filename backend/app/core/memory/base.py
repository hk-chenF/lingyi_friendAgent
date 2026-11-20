"""记忆层接口（技术栈文档 §4.3）。

每层记忆独立接口，层内实现可替换（如 L3 未来从 pgvector 换 Qdrant，§7）。
"""

import uuid
from typing import Protocol

from app.core.context.assembler import MessageRef


class WorkingMemoryProvider(Protocol):
    """L1 工作记忆：最近 N 轮原文。"""

    async def recent_messages(
        self, conversation_id: uuid.UUID, limit: int
    ) -> list[MessageRef]: ...


class SummaryProvider(Protocol):
    """L2 会话摘要：每会话滚动摘要。"""

    async def get_summary(self, conversation_id: uuid.UUID) -> str | None: ...


class ProfileProvider(Protocol):
    """L4 用户画像：结构化事实，按置信度取 Top-K。"""

    async def top_facts(self, user_id: uuid.UUID, limit: int) -> list[str]: ...


class EpisodicMemoryProvider(Protocol):
    """L3 情景记忆：向量检索注入（当前用户消息 → 相关历史片段）。"""

    async def search(
        self,
        query: str,
        user_id: uuid.UUID,
        limit: int,
        *,
        exclude_conversation_id: uuid.UUID | None = None,
    ) -> list[str]: ...
