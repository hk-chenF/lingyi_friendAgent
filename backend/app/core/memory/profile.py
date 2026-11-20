"""L4 用户画像事实：memory_facts 表（§4.3，一期简版）。"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MemoryFact


class DbProfileProvider:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def top_facts(self, user_id: uuid.UUID, limit: int) -> list[str]:
        rows = await self._session.scalars(
            select(MemoryFact.content)
            .where(MemoryFact.user_id == user_id, MemoryFact.is_active.is_(True))
            .order_by(MemoryFact.confidence.desc())
            .limit(limit)
        )
        return list(rows.all())
