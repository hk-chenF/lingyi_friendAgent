"""L2 会话滚动摘要：memory_summaries 表（§4.3，一期）。"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MemorySummary


class DbSummaryProvider:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_summary(self, conversation_id: uuid.UUID) -> str | None:
        row = await self._session.scalar(
            select(MemorySummary).where(MemorySummary.conversation_id == conversation_id)
        )
        return row.content if row else None
