import os

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr, ValidationError

from src.config.settings import (
    AppSettings,
    AuthSettings,
    RateLimitRule,
    RateLimitSettings,
    Settings,
)
from src.infra.db.base import Base
from src.main import create_app


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """配置测试不能受开发者本机环境变量影响（.env 文件用 _env_file=None 屏蔽）。

    CI 与生成项目的 .env 里都会设置 AUTH__SECRET_KEY 等值，不隔离会让“默认密钥”类断言失效。
    """
    prefixes = ("APP__", "AUTH__", "SERVER__", "RATE_LIMIT__", "DATABASE__", "REDIS__")
    for key in list(os.environ):
        if key.startswith(prefixes) or key == "CORS_ORIGINS":
            monkeypatch.delenv(key)


def test_env_overrides_toml(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).server.port == 18089  # 来自 config.toml
    monkeypatch.setenv("SERVER__PORT", "29999")
    monkeypatch.setenv("RATE_LIMIT__DEFAULT__LIMIT", "7")
    settings = Settings(_env_file=None)
    assert settings.server.port == 29999
    assert settings.rate_limit.default.limit == 7
    # 只覆盖了一个嵌套字段，同级的其他 TOML 值仍然保留
    assert settings.rate_limit.default.window_seconds == 60
    assert "/api/v1/auth/login" in settings.rate_limit.rules


def test_prod_rejects_default_secret() -> None:
    with pytest.raises(ValidationError, match="AUTH__SECRET_KEY"):
        Settings(_env_file=None, app=AppSettings(env="prod"))
    Settings(
        _env_file=None,
        app=AppSettings(env="prod"),
        auth=AuthSettings(secret_key=SecretStr("x" * 40)),
        cors_origins=["https://example.com"],
    )


def test_prod_hides_docs() -> None:
    app = create_app(
        Settings(
            _env_file=None,
            app=AppSettings(env="prod"),
            auth=AuthSettings(secret_key=SecretStr("x" * 40)),
            cors_origins=["https://example.com"],
        )
    )
    assert app.docs_url is None
    assert app.openapi_url is None


async def test_rate_limit(settings: Settings) -> None:
    settings.rate_limit = RateLimitSettings(
        enabled=True,
        rules={"/api/v1/auth/login": RateLimitRule(limit=2, window_seconds=60)},
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as c:
            payload = {"email": "nobody@example.com", "password": "x"}
            codes = [
                (await c.post("/api/v1/auth/login", json=payload)).status_code
                for _ in range(3)
            ]
            assert codes == [401, 401, 429]
            # 健康检查不受限流影响
            assert (await c.get("/health/live")).status_code == 200
