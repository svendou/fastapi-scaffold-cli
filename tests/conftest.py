"""测试夹具：SQLite 临时库 + 进程内缓存/队列，不依赖 PostgreSQL / Redis。"""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.config.settings import (
    AppSettings,
    AuthSettings,
    DatabaseSettings,
    LoggingSettings,
    RateLimitSettings,
    RedisSettings,
    Settings,
)
from app.infra.db.base import Base
from app.main import create_app

PASSWORD = "Passw0rd!123"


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
        auth=AuthSettings(secret_key=SecretStr("t" * 48), bcrypt_rounds=4),
        logging=LoggingSettings(level="WARNING"),
        rate_limit=RateLimitSettings(enabled=False),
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


async def register_and_login(
    client: AsyncClient, name: str = "alice"
) -> dict[str, str]:
    email = f"{name}@example.com"
    r = await client.post(
        "/api/v1/auth/register",
        json={"username": name, "email": email, "password": PASSWORD},
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


@pytest.fixture
async def auth_headers(client: AsyncClient) -> dict[str, str]:
    return await register_and_login(client)
