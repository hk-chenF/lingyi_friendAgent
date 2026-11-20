"""主动呼唤记录(方案文档 ai-companion-desktop-proactive-plan.md §1.1)。

一行 = 零一的一次主动发呼:内容原文存在 content,载体会话在 conversation_id。
用户 24h 内回复 → status=responded,会话转普通对话;无回复 → status=expired,
会话被删除(conversation_id 因 ON DELETE SET NULL 置空),只留下这条记录。

unique(user_id, window_key) 是幂等的关键:调度器重启 / 重复 tick 都不会
在同一个时间窗对同一用户发第二次。
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPkMixin


class ProactiveInvitation(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "proactive_invitations"
    __table_args__ = (
        UniqueConstraint("user_id", "window_key", name="uq_proactive_invitations_user_window"),
        # 客户端轮询:GET /proactive/invitations?status=pending
        Index("ix_proactive_invitations_user_status", "user_id", "status"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    persona_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("personas.id", ondelete="RESTRICT"))
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL")
    )
    # 如 "2026-11-17:weekday_tea";手动触发用 "manual:<uuid>"
    window_key: Mapped[str] = mapped_column(String(64))
    window: Mapped[str] = mapped_column(String(32))  # weekday_tea / manual / …
    content: Mapped[str] = mapped_column(Text)  # 呼唤原文——过期后"只保留的记录"
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|responded|expired
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
