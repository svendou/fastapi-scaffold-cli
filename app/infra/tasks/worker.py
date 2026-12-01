"""ARQ worker 入口：arq app.infra.tasks.worker.WorkerSettings"""

from typing import Any, ClassVar

from arq.connections import RedisSettings as ArqRedisSettings

from app.config.logging import setup_logging
from app.config.settings import get_settings
from app.infra.tasks.jobs import JOBS, JobFunc

_settings = get_settings()
setup_logging(_settings.logging)
if not _settings.redis.enabled or _settings.redis.url is None:
    raise SystemExit(
        "ARQ worker 需要 Redis：在 config.toml 的 [redis] 中设置 enabled = true，并在 .env 中填写 REDIS__URL 后再启动。"
        "不需要后台任务进程时不必启动 worker（未开启 Redis 时任务在 API 进程内执行）"
    )


async def on_startup(ctx: dict[str, Any]) -> None:
    ctx["settings"] = _settings


class WorkerSettings:
    functions: ClassVar[list[JobFunc]] = JOBS
    on_startup = on_startup
    redis_settings = ArqRedisSettings.from_dsn(_settings.redis.url.get_secret_value())
    max_jobs = _settings.tasks.max_jobs
    job_timeout = _settings.tasks.job_timeout_seconds
    keep_result = _settings.tasks.keep_result_seconds
    health_check_interval = 30  # 配合 `arq --check` 做容器健康检查
