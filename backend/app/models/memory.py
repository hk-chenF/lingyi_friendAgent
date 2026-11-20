"""记忆系统存储（技术栈文档 §4.3 四层记忆）。"""

import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPkMixin


class MemoryFact(UUIDPkMixin, TimestampMixin, Base):
    """L4 用户画像：结构化事实，LLM 异步抽取 + 去重合并（一期简版）。"""

    __tablename__ = "memory_facts"
    __table_args__ = (
        # 上下文组装时按 (类型, 置信度) 取 Top-K（§4.3）
        Index("ix_memory_facts_user_type_conf", "user_id", "fact_type", "confidence"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    fact_type: Mapped[str] = mapped_column(String(32))  # address|preference|event|relationship
    content: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)  # 被覆盖的事实置 False


class MemorySummary(UUIDPkMixin, TimestampMixin, Base):
    """L2 会话滚动摘要：每会话一条，回复完成后异步更新（一期）。"""

    __tablename__ = "memory_summaries"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), unique=True
    )
    content: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int | None] = mapped_column(Integer)
    summarized_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )  # 摘要已覆盖到的消息时间点


class Embedding(UUIDPkMixin, Base):
    """L3 情景记忆切片（pgvector，二期启用；一期仅建表占位）。

    embedding 维度须与所选 embedding 模型一致（当前按 1024 预留）。
    二期入库后再按量级建 ivfflat / hnsw 索引。
    """

    __tablename__ = "embeddings"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL")
    )
    chunk: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(1024))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
