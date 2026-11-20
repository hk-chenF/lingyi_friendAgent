"""健康检查。"""

from fastapi import APIRouter, Depends
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.redis import get_redis
from app.db.session import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> dict[str, str]:
    """存活探针：db / redis 不通不报错，只标记状态。"""
    result: dict[str, str] = {
        "status": "ok",
        "service": "ai-companion",
        "env": get_settings().env,
        "db": "up",
        "redis": "up",
    }
    try:
        await db.execute(select(1))
    except Exception:
        result["db"] = "down"
    try:
        await redis.ping()
    except Exception:
        result["redis"] = "down"
    return result
