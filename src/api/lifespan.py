"""应用生命周期：创建并释放全部共享资源（数据库、Redis、HTTP 客户端、任务队列）。

所有资源挂在 app.state 上，通过 src/api/dependencies.py 注入到路由，禁止模块级全局单例。
"""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from arq import create_pool
from arq.connections import RedisSettings as ArqRedisSettings
from fastapi import FastAPI
from loguru import logger
from redis.asyncio import Redis

from src.config.settings import Settings
from src.infra.cache.memory_cache import MemoryCache
from src.infra.cache.rate_limiter import MemoryRateLimiter, RedisRateLimiter
from src.infra.cache.redis_cache import RedisCache
from src.infra.db.engine import create_engine, create_session_factory
from src.infra.security.jwt import JwtTokenService
from src.infra.security.password import BcryptPasswordHasher
from src.infra.tasks.jobs import JOBS
from src.infra.tasks.queue import ArqTaskQueue, LocalTaskQueue


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    state = app.state

    async with AsyncExitStack() as stack:
        # 数据库：默认关闭；关闭时不创建连接，依赖数据库的接口返回 503 并提示开启方法
        state.engine = None
        state.session_factory = None
        if settings.database.enabled:
            state.engine = create_engine(settings.database)
            stack.push_async_callback(state.engine.dispose)
            state.session_factory = create_session_factory(state.engine)
        else:
            logger.info(
                "database.enabled=false：未连接数据库，依赖数据库的接口将返回 503"
            )

        # 出站 HTTP：全局复用连接池，并限制连接数
        state.http_client = httpx.AsyncClient(
            timeout=settings.http.timeout_seconds,
            limits=httpx.Limits(
                max_connections=settings.http.max_connections,
                max_keepalive_connections=settings.http.max_keepalive_connections,
            ),
        )
        stack.push_async_callback(state.http_client.aclose)

        # Redis：缓存 / 限流 / 任务队列；关闭时降级为进程内实现
        if settings.redis.enabled and settings.redis.url is not None:
            redis_url = settings.redis.url.get_secret_value()
            redis = Redis.from_url(
                redis_url,
                max_connections=settings.redis.max_connections,
                socket_timeout=settings.redis.socket_timeout,
                socket_connect_timeout=settings.redis.socket_connect_timeout,
                health_check_interval=30,
            )
            stack.push_async_callback(redis.aclose)
            state.cache = RedisCache(redis)
            state.rate_limiter = RedisRateLimiter(redis)
            arq_pool = await create_pool(ArqRedisSettings.from_dsn(redis_url))
            stack.push_async_callback(arq_pool.aclose)
            state.task_queue = ArqTaskQueue(arq_pool)
        else:
            logger.info(
                "redis.enabled=false：缓存/限流/任务队列使用进程内实现（多 worker 之间不共享）"
            )
            state.cache = MemoryCache()
            state.rate_limiter = MemoryRateLimiter()
            local_queue = LocalTaskQueue(JOBS)
            stack.push_async_callback(local_queue.drain)
            state.task_queue = local_queue

        # 安全
        state.password_hasher = BcryptPasswordHasher(settings.auth.bcrypt_rounds)
        state.token_service = JwtTokenService(settings.auth)

        logger.info(
            "{} 启动完成 env={} port={}",
            settings.app.name,
            settings.app.env,
            settings.server.port,
        )
        yield
        logger.info("收到关闭信号，开始释放资源")
    logger.info("资源释放完成")
