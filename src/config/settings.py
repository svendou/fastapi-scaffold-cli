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
    """数据库默认关闭。开启后必须提供连接地址，项目不负责部署数据库。"""

    enabled: bool = False
    # 开关在 config.toml；地址含密码，在 .env 的 DATABASE__URL 中填写，
    # 例：postgresql+asyncpg://user:password@host:5432/dbname
    url: SecretStr | None = None
    # 部署时（deploy.sh）是否自动执行迁移。默认关闭：连接已有的线上库时不会被改动表结构；
    # 表结构由本项目的 alembic 管理时再开启。应用启动本身从不建表
    migrate_on_deploy: bool = False
    pool_size: int = 10
    max_overflow: int = 20
    pool_timeout: float = 30
    pool_recycle: int = 1800
    echo: bool = False


class RedisSettings(BaseModel):
    """Redis 默认关闭：缓存 / 限流 / 任务队列使用进程内实现（单进程有效，多 worker 间不共享）。
    开启后必须提供连接地址，项目不负责部署 Redis。"""

    enabled: bool = False
    # 开关在 config.toml；地址在 .env 的 REDIS__URL 中填写，例：redis://:password@host:6379/0
    url: SecretStr | None = None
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


class LLMModelSettings(BaseModel):
    """一个具名模型。model / base_url 写在 config.toml，api_key 放 .env。"""

    model: str  # 服务商的模型 ID，如 qwen-max、gpt-4o-mini
    base_url: str  # OpenAI 兼容接口地址，如 https://api.openai.com/v1
    # 密钥放 .env：LLM__MODELS__<名称>__API_KEY=sk-xxx（名称不区分大小写）
    api_key: SecretStr | None = None
    timeout_seconds: float | None = None  # 不填则用 [llm] timeout_seconds


class LLMSettings(BaseModel):
    """可配置多个模型，调用时用 model_name 选择；不传时使用 default。"""

    default: str | None = None
    timeout_seconds: float = 120
    models: dict[str, LLMModelSettings] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_default(self) -> Self:
        if not self.default:
            self.default = None
        elif self.default not in self.models:
            names = "、".join(self.models) or "（尚未配置任何模型）"
            raise ValueError(
                f"[llm] default = {self.default!r} 不在已配置的模型中，可用：{names}"
            )
        return self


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
        # 开关打开就必须给出连接地址，避免带着占位地址启动后才在请求时报错
        if self.database.enabled and not _has_value(self.database.url):
            raise ValueError(
                "database.enabled=true 时必须配置数据库地址：在 .env 中填写 DATABASE__URL，"
                "如 postgresql+asyncpg://user:password@host:5432/dbname"
            )
        if self.database.enabled:
            _check_database_url(self.database.url.get_secret_value())
        if self.redis.enabled and not _has_value(self.redis.url):
            raise ValueError(
                "redis.enabled=true 时必须配置 Redis 地址：在 .env 中填写 REDIS__URL，"
                "如 redis://:password@host:6379/0"
            )
        if self.app.env == "prod":
            secret = self.auth.secret_key.get_secret_value()
            if secret == DEFAULT_SECRET_KEY or len(secret) < 32:
                raise ValueError(
                    "生产环境必须通过 AUTH__SECRET_KEY 设置 ≥32 位随机密钥"
                )
            if "*" in self.cors_origins:
                raise ValueError("生产环境 cors_origins 不允许使用 *")
        return self


# 支持的数据库与对应的异步驱动；sqlite 仅用于测试
SUPPORTED_DATABASE_SCHEMES = {
    "postgresql+asyncpg": "postgresql+asyncpg://user:password@host:5432/dbname",
    "mysql+aiomysql": "mysql+aiomysql://user:password@host:3306/dbname?charset=utf8mb4",
    "sqlite+aiosqlite": "sqlite+aiosqlite:///./app.db",
}


def _check_database_url(url: str) -> None:
    scheme = url.split("://", 1)[0].lower()
    if scheme in SUPPORTED_DATABASE_SCHEMES:
        return
    examples = "；".join(SUPPORTED_DATABASE_SCHEMES.values())
    raise ValueError(
        f"数据库地址（.env 中的 DATABASE__URL）使用了不支持的驱动 {scheme!r}，"
        f"必须使用异步驱动，例如：{examples}"
    )


def _has_value(secret: SecretStr | None) -> bool:
    return secret is not None and bool(secret.get_secret_value().strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
