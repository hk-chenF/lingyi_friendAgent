"""L1 工作记忆：messages 表最近 N 轮原文（§4.3）。"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context.assembler import MessageRef
from app.models import Message


class DbWorkingMemory:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def recent_messages(
        self, conversation_id: uuid.UUID, limit: int
    ) -> list[MessageRef]:
        rows = await self._session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        return [MessageRef(role=m.role, content=m.content) for m in reversed(rows.all())]
