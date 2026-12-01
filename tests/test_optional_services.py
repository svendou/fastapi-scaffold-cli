"""数据库 / Redis 默认关闭：不配置也能启动；开启时必须填写正确的连接地址。"""

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr, ValidationError

from app.config.settings import (
    AppSettings,
    AuthSettings,
    DatabaseSettings,
    RateLimitSettings,
    RedisSettings,
    Settings,
)
from app.main import create_app


def test_database_and_redis_are_off_by_default() -> None:
    settings = Settings(_env_file=None)
    assert settings.database.enabled is False
    assert settings.redis.enabled is False


@pytest.mark.parametrize(
    "kwargs",
    [
        {"database": DatabaseSettings(enabled=True)},
        {"database": DatabaseSettings(enabled=True, url=SecretStr("  "))},
        {"redis": RedisSettings(enabled=True)},
    ],
)
def test_enabled_without_url_fails_fast(kwargs: dict) -> None:
    with pytest.raises(ValidationError, match="必须配置"):
        Settings(_env_file=None, **kwargs)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://u:p@h:5432/db",
        "mysql+aiomysql://u:p@h:3306/db?charset=utf8mb4",
        "sqlite+aiosqlite:///./x.db",
    ],
)
def test_supported_database_urls(url: str) -> None:
    Settings(
        _env_file=None, database=DatabaseSettings(enabled=True, url=SecretStr(url))
    )


@pytest.mark.parametrize(
    "url", ["postgresql://u:p@h/db", "mysql://u:p@h/db", "mysql+pymysql://u:p@h/db"]
)
def test_sync_drivers_are_rejected_with_examples(url: str) -> None:
    with pytest.raises(ValidationError, match=r"mysql\+aiomysql://"):
        Settings(
            _env_file=None, database=DatabaseSettings(enabled=True, url=SecretStr(url))
        )


async def test_app_runs_without_database() -> None:
    settings = Settings(
        _env_file=None,
        app=AppSettings(env="test"),
        auth=AuthSettings(secret_key=SecretStr("t" * 48), bcrypt_rounds=4),
        rate_limit=RateLimitSettings(enabled=False),
    )
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        ready = await client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["checks"] == {"cache": True}  # 未启用的数据库不检查

        # 依赖数据库的接口返回 503，并说明怎么开启
        r = await client.post(
            "/api/v1/auth/login", json={"email": "a@example.com", "password": "x"}
        )
        assert r.status_code == 503
        body = r.json()
        assert body["code"] == "FEATURE_DISABLED"
        assert "config.toml" in body["message"]
        assert "DATABASE__URL" in body["message"]


def test_migrate_entrypoint_skips_unless_allowed(monkeypatch, capsys) -> None:
    """部署时默认不迁移：连接已有线上库时不改动表结构。"""
    import app.migrate as migrate

    calls: list[str] = []
    monkeypatch.setattr(migrate.command, "upgrade", lambda cfg, rev: calls.append(rev))

    def use(**database) -> None:
        settings = Settings(_env_file=None, database=DatabaseSettings(**database))
        monkeypatch.setattr(migrate, "get_settings", lambda: settings)

    use()  # 未启用数据库
    assert migrate.main([]) == 0 and migrate.main(["--force"]) == 0
    assert calls == []

    url = SecretStr("sqlite+aiosqlite:///./x.db")
    use(enabled=True, url=url)  # 启用了，但 migrate_on_deploy=false
    assert migrate.main([]) == 0
    assert calls == []
    assert "migrate_on_deploy=false" in capsys.readouterr().out
    assert migrate.main(["--force"]) == 0  # 手动 ./deploy.sh migrate
    assert calls == ["head"]

    use(enabled=True, url=url, migrate_on_deploy=True)
    assert migrate.main([]) == 0
    assert calls == ["head", "head"]
