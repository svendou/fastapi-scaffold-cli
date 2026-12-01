"""依赖注入组合根：把 infra 实现装配成业务层需要的端口与服务。

路由只从这里取依赖（XxxDep），不直接 import infra 层，也不直接访问 app.state。
业务服务的装配由 `fastapi-scaffold add` 自动追加在下方的“业务服务”区域。
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import Depends, Query, Request
from redis.asyncio import Redis

from src.application.errors import FeatureDisabledError
from src.application.ports import LanguageModel, UnitOfWork
from src.config.settings import Settings
from src.infra.db.unit_of_work import SqlAlchemyUnitOfWork

# 无 I/O 的取值依赖使用 async def：直接在事件循环中执行，避免线程池调度开销


async def get_settings(request: Request) -> Settings:
    return request.app.state.settings


async def get_uow(request: Request) -> AsyncIterator[UnitOfWork]:
    session_factory = request.app.state.session_factory
    if session_factory is None:
        raise FeatureDisabledError(
            "数据库未启用：在 config.toml 的 [database] 中设置 enabled = true，并在 .env 中填写 DATABASE__URL"
        )
    # 退出时关闭 Session，未 commit 的修改自动回滚
    async with session_factory() as session:
        yield SqlAlchemyUnitOfWork(session)


async def get_redis(request: Request) -> Redis:
    redis = request.app.state.redis
    if redis is None:
        raise FeatureDisabledError(
            "Redis 未启用：在 config.toml 的 [redis] 中设置 enabled = true，并在 .env 中填写 REDIS__URL"
        )
    return redis


async def get_http_client(request: Request) -> httpx.AsyncClient:
    return request.app.state.http_client


SettingsDep = Annotated[Settings, Depends(get_settings)]
UoWDep = Annotated[UnitOfWork, Depends(get_uow)]
RedisDep = Annotated[Redis, Depends(get_redis)]
HttpClientDep = Annotated[httpx.AsyncClient, Depends(get_http_client)]


async def get_language_model(request: Request) -> LanguageModel:
    llm = request.app.state.language_model
    if llm is None:
        raise FeatureDisabledError(
            "大模型未启用：在 config.toml 的 [llm] 中设置 enabled = true，添加 [llm.models.<名称>]，"
            "并在 .env 中填写 LLM__MODELS__<名称>__API_KEY"
        )
    return llm


LanguageModelDep = Annotated[LanguageModel, Depends(get_language_model)]


# ---------- 业务服务 ----------


# [scaffold:service-dependencies] fastapi-scaffold add 在此行之前插入新服务依赖，勿删除


# ---------- 通用参数 ----------


@dataclass(slots=True)
class PageParams:
    page: Annotated[int, Query(ge=1, description="页码，从 1 开始")] = 1
    page_size: Annotated[int, Query(ge=1, le=100, description="每页条数")] = 20


PageParamsDep = Annotated[PageParams, Depends()]
