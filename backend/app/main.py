"""应用入口：uvicorn app.main:app --reload（在 backend/ 目录下运行）。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.v1.router import api_router
from app.config import get_settings
from app.db.redis import close_redis
from app.db.session import dispose_engine
from app.jobs import background_runner
from app.jobs.scheduler import proactive_scheduler
from app.logging import setup_logging
from app.startup import seed_defaults


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    setup_logging(settings.env)
    await background_runner.start()
    await seed_defaults()  # 先种子后调度:主动呼唤依赖默认人设已就位
    await proactive_scheduler.start()
    try:
        yield
    finally:
        await proactive_scheduler.stop()
        await background_runner.stop()
        await close_redis()
        await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="AI Companion API",
        version=__version__,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router, prefix="/api/v1")

    @app.get("/")
    async def root() -> dict[str, str]:
        return {"service": "ai-companion", "docs": "/docs", "health": "/api/v1/health"}

    return app


app = create_app()
