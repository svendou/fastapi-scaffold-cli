import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from src.api.app import create_app
from src.config.settings import AppSettings, Settings


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """配置测试不能受开发者本机环境变量影响（.env 文件用 _env_file=None 屏蔽）。"""
    prefixes = ("APP__", "SERVER__", "DATABASE__", "REDIS__")
    for key in list(os.environ):
        if key.startswith(prefixes) or key == "CORS_ORIGINS":
            monkeypatch.delenv(key)


def test_env_overrides_toml(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).server.port == 18089  # 来自 config.toml
    monkeypatch.setenv("SERVER__PORT", "29999")
    settings = Settings(_env_file=None)
    assert settings.server.port == 29999
    # 只覆盖了一个嵌套字段，同级的其他 TOML 值仍然保留
    assert settings.server.host == "0.0.0.0"


@pytest.mark.parametrize("wildcard", [True, False])
async def test_prod_cors_from_dotenv(tmp_path: Path, wildcard: bool) -> None:
    origin = "https://app.example.com"
    allowed_origin = "*" if wildcard else origin
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"""APP__ENV=prod\nCORS_ORIGINS='["{allowed_origin}"]'\n""", encoding="utf-8"
    )
    settings = Settings(_env_file=env_file)
    assert settings.app.env == "prod"
    assert settings.cors_origins == [allowed_origin]
    transport = ASGITransport(app=create_app(settings))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.options(
            "/health/live",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == allowed_origin
    assert response.headers.get("access-control-allow-credentials") == (
        None if wildcard else "true"
    )


def test_prod_hides_docs() -> None:
    app = create_app(
        Settings(
            _env_file=None,
            app=AppSettings(env="prod"),
            cors_origins=["https://example.com"],
        )
    )
    assert app.docs_url is None
    assert app.openapi_url is None
