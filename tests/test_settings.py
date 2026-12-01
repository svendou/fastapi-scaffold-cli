import os

import pytest
from pydantic import ValidationError

from src.config.settings import AppSettings, Settings
from src.main import create_app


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


def test_prod_rejects_wildcard_cors() -> None:
    with pytest.raises(ValidationError, match="cors_origins"):
        Settings(_env_file=None, app=AppSettings(env="prod"), cors_origins=["*"])
    Settings(
        _env_file=None,
        app=AppSettings(env="prod"),
        cors_origins=["https://example.com"],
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
