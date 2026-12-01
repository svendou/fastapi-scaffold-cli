"""应用生命周期：按 config.toml 的开关创建并释放共享资源。

- [database] / [redis] / [llm] 的 enabled = true 才会创建对应的引擎 / 客户端
- 开关关闭时什么都不创建、不连接，依赖它们的接口返回 503 并提示如何开启
- 所有资源挂在 app.state 上，通过 src/api/dependencies.py 注入到路由，禁止模块级全局单例
"""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from fastapi import FastAPI
from loguru import logger
from redis.asyncio import Redis

from src.config.settings import Settings
from src.infra.db.engine import create_engine, create_session_factory


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    state = app.state

    async with AsyncExitStack() as stack:
        # 数据库
        state.engine = None
        state.session_factory = None
        if settings.database.enabled:
            state.engine = create_engine(settings.database)
            stack.push_async_callback(state.engine.dispose)
            state.session_factory = create_session_factory(state.engine)
        else:
            logger.info("database.enabled=false：未连接数据库")

        # Redis
        state.redis = None
        if settings.redis.enabled and settings.redis.url is not None:
            state.redis = Redis.from_url(
                settings.redis.url.get_secret_value(),
                max_connections=settings.redis.max_connections,
                socket_timeout=settings.redis.socket_timeout,
                socket_connect_timeout=settings.redis.socket_connect_timeout,
                health_check_interval=30,
            )
            stack.push_async_callback(state.redis.aclose)
        else:
            logger.info("redis.enabled=false：未连接 Redis")

        # 出站 HTTP：全局复用连接池，并限制连接数
        state.http_client = httpx.AsyncClient(
            timeout=settings.http.timeout_seconds,
            limits=httpx.Limits(
                max_connections=settings.http.max_connections,
                max_keepalive_connections=settings.http.max_keepalive_connections,
            ),
        )
        stack.push_async_callback(state.http_client.aclose)

        # 大模型（LangChain）：[llm] enabled = true 才创建，模型在第一次使用时初始化
        state.language_model = None
        if settings.llm.enabled:
            # 延迟导入：LangChain 导入较重，未启用时不加载
            from src.infra.adapters.llm import LLMClient

            # 模型调用耗时长，使用独立的连接池和超时；LangChain 同步 / 异步各需要一个客户端
            model_http = await stack.enter_async_context(
                httpx.AsyncClient(timeout=settings.llm.timeout_seconds)
            )
            model_sync_http = stack.enter_context(
                httpx.Client(timeout=settings.llm.timeout_seconds)
            )
            state.language_model = LLMClient(settings.llm, model_http, model_sync_http)
        else:
            logger.info("llm.enabled=false：未初始化大模型")

        logger.info(
            "{} 启动完成 env={} port={}",
            settings.app.name,
            settings.app.env,
            settings.server.port,
        )
        yield
        logger.info("收到关闭信号，开始释放资源")
    logger.info("资源释放完成")
