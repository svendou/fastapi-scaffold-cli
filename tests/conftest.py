"""测试夹具：SQLite 临时库，不依赖 PostgreSQL / MySQL / Redis。"""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from src.api.app import create_app
from src.config.settings import (
    AppSettings,
    DatabaseSettings,
    LoggingSettings,
    RedisSettings,
    Settings,
)
from src.infra.db.base import Base


@pytest.fixture
def settings(tmp_path) -> Settings:
    db_file = (tmp_path / "test.db").as_posix()
    return Settings(
        _env_file=None,  # 不读取开发者本机的 .env
        app=AppSettings(env="test"),
        database=DatabaseSettings(
            enabled=True, url=SecretStr(f"sqlite+aiosqlite:///{db_file}")
        ),
        redis=RedisSettings(enabled=False),
        logging=LoggingSettings(level="WARNING"),
    )


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    # ASGITransport 不会触发 lifespan，这里手动进入
    async with application.router.lifespan_context(application):
        async with application.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c
