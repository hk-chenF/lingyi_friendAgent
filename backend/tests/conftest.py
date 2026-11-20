"""pytest 公共夹具。"""

from collections.abc import AsyncIterator, Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.db.redis import get_redis
from app.db.session import get_db
from app.main import create_app


@pytest.fixture(autouse=True)
def _disable_proactive_scheduler(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """测试里一律不启动主动呼唤调度器。

    调度器直接用 SessionLocal 连真库:开发机 PG 在跑时,若不关掉,
    TestClient 的 lifespan 会在测试期间真实发呼。
    """
    monkeypatch.setenv("APP_PROACTIVE_ENABLED", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class _NoDBSession:
    """测试桩：让 /health 的数据库探测走 down 分支，无需真实 PG。"""

    async def execute(self, *args: object, **kwargs: object) -> None:
        raise RuntimeError("no database in tests")


class _NoRedis:
    async def ping(self) -> None:
        raise RuntimeError("no redis in tests")


async def _override_db() -> AsyncIterator[_NoDBSession]:
    yield _NoDBSession()


async def _override_redis() -> _NoRedis:
    return _NoRedis()


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_redis] = _override_redis
    with TestClient(app) as c:
        yield c


# pydantic-settings 的 _env_file=None 只挡 .env 文件，挡不住 OS 级环境变量：
# 开发机上真实存在的 DEEPSEEK_API_KEY 等会泄进测试。这里统一清除。
_PROVIDER_KEY_VARS = [
    "DEEPSEEK_API_KEY",
    "ZHIPU_API_KEY",
    "DASHSCOPE_API_KEY",
    "OPENAI_API_KEY",
]


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """纯内存配置：不读 .env，也屏蔽本机 OS 环境变量，保证测试确定性。"""
    for var in _PROVIDER_KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    return Settings(_env_file=None)
