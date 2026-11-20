"""Redis 客户端（连接惰性建立，随应用关闭）。"""

from redis.asyncio import Redis

from app.config import get_settings

_redis: Redis | None = None


def get_redis() -> Redis:
    """FastAPI 依赖：全局共享客户端（redis-py 内部维护连接池，按需建连）。"""
    global _redis
    if _redis is None:
        _redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    return _redis


async def close_redis() -> None:
    global _redis
    if _redis is not None:
        await _redis.aclose()
        _redis = None
