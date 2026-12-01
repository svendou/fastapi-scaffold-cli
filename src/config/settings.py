"""应用配置：config.toml 提供非敏感默认值，.env / 环境变量覆盖。

优先级（高 → 低）：构造参数 > 环境变量 > .env > config.toml > 代码默认值
嵌套字段用双下划线映射：SERVER__PORT → settings.server.port
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_SECRET_KEY = "CHANGE_ME"  # noqa: S105 - 占位值，生产环境启动时会被校验拒绝


class AppSettings(BaseModel):
    name: str = "FastAPI App"
    version: str = "0.1.0"
    env: Literal["dev", "test", "prod"] = "dev"
    # 请求体总大小上限（字节），防止超大请求耗尽内存；上传接口可在路由上单独放宽
    max_body_size: int = 10 * 1024 * 1024

    @property
    def docs_enabled(self) -> bool:
        return self.env != "prod"


class ServerSettings(BaseModel):
    """uvicorn 启动参数。本地 `python -m src.main` 与容器共用同一份配置。"""

    host: str = "0.0.0.0"
    port: int = Field(default=18089, ge=1, le=65535)
    reload: bool = False
    workers: int = Field(default=1, ge=1)
    backlog: int = 2048
    limit_concurrency: int | None = None
    # worker 处理满 N 个请求后自动重启，回收碎片化/泄漏的内存
    limit_max_requests: int | None = 10000
    timeout_keep_alive: int = 5
    timeout_graceful_shutdown: int = 30
    proxy_headers: bool = True
    # 信任哪些反向代理的 X-Forwarded-For；容器内由网关转发时改成网关 IP 或 "*"
    forwarded_allow_ips: str = "127.0.0.1"
    # 请求日志由 RequestContextMiddleware 结构化输出，默认关闭 uvicorn 自带 access log
    access_log: bool = False


class LoggingSettings(BaseModel):
    level: str = "INFO"
    json_format: bool = False
    file_path: str | None = None  # 容器内建议为空，只写 stdout
    rotation: str = "100 MB"
    retention: str = "30 days"


class HTTPSettings(BaseModel):
    timeout_seconds: float = 30
    max_connections: int = 100
    max_keepalive_connections: int = 20


class AuthSettings(BaseModel):
    secret_key: SecretStr = SecretStr(DEFAULT_SECRET_KEY)
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    bcrypt_rounds: int = Field(default=12, ge=4, le=16)


class DatabaseSettings(BaseModel):
    url: SecretStr = SecretStr("postgresql+asyncpg://app:app@localhost:5432/appdb")
    pool_size: int = 10
    max_overflow: int = 20
    pool_timeout: float = 30
    pool_recycle: int = 1800
    echo: bool = False


class RedisSettings(BaseModel):
    # 关闭后自动降级为进程内缓存/限流/任务队列，便于无 Redis 的本地开发与测试
    enabled: bool = True
    url: SecretStr = SecretStr("redis://localhost:6379/0")
    max_connections: int = 50
    socket_timeout: float = 5
    socket_connect_timeout: float = 5


class CacheSettings(BaseModel):
    default_ttl: int = 300
    item_ttl: int = 600


class RateLimitRule(BaseModel):
    limit: int = Field(ge=1)
    window_seconds: int = Field(ge=1)


class RateLimitSettings(BaseModel):
    enabled: bool = True
    default: RateLimitRule = RateLimitRule(limit=120, window_seconds=60)
    rules: dict[str, RateLimitRule] = Field(default_factory=dict)
    exempt_paths: list[str] = Field(
        default_factory=lambda: ["/health/live", "/health/ready"]
    )


class TaskSettings(BaseModel):
    max_jobs: int = 10
    job_timeout_seconds: int = 300
    keep_result_seconds: int = 3600


class LLMSettings(BaseModel):
    base_url: str = "https://api.openai.com/v1"
    api_key: SecretStr | None = None
    default_model: str = "gpt-4o-mini"
    timeout_seconds: float = 120


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        toml_file=ROOT_DIR / "config.toml",
        extra="ignore",
    )

    app: AppSettings = AppSettings()
    server: ServerSettings = ServerSettings()
    logging: LoggingSettings = LoggingSettings()
    http: HTTPSettings = HTTPSettings()
    auth: AuthSettings = AuthSettings()
    database: DatabaseSettings = DatabaseSettings()
    redis: RedisSettings = RedisSettings()
    cache: CacheSettings = CacheSettings()
    rate_limit: RateLimitSettings = RateLimitSettings()
    tasks: TaskSettings = TaskSettings()
    llm: LLMSettings = LLMSettings()
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # 返回顺序即优先级：TOML 放在环境变量之后，保证 .env 能覆盖 TOML
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            TomlConfigSettingsSource(settings_cls),
            file_secret_settings,
        )

    @model_validator(mode="after")
    def _check_production_safety(self) -> Self:
        if self.app.env == "prod":
            secret = self.auth.secret_key.get_secret_value()
            if secret == DEFAULT_SECRET_KEY or len(secret) < 32:
                raise ValueError(
                    "生产环境必须通过 AUTH__SECRET_KEY 设置 ≥32 位随机密钥"
                )
            if "*" in self.cors_origins:
                raise ValueError("生产环境 cors_origins 不允许使用 *")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
