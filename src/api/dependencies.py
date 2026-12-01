"""依赖注入组合根：把 infra 实现装配成业务层需要的端口与服务。

路由只从这里取依赖（XxxDep），不直接 import infra 层，也不直接访问 app.state。
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.application.errors import AuthenticationError, FeatureDisabledError
from src.application.ports import CacheStore, LanguageModel, TaskQueue, UnitOfWork
from src.application.use_cases.auth import AuthService
from src.application.use_cases.items import ItemService
from src.config.settings import Settings
from src.domain.entities.user import User
from src.infra.adapters.llm import OpenAICompatibleLLM
from src.infra.db.unit_of_work import SqlAlchemyUnitOfWork

# 无 I/O 的取值依赖使用 async def：直接在事件循环中执行，避免线程池调度开销


async def get_settings(request: Request) -> Settings:
    return request.app.state.settings


async def get_uow(request: Request) -> AsyncIterator[UnitOfWork]:
    session_factory = request.app.state.session_factory
    if session_factory is None:
        raise FeatureDisabledError(
            "数据库未启用：在 config.toml 设置 [database] enabled = true，"
            "并在 .env 配置 DATABASE__URL"
        )
    # 退出时关闭 Session，未 commit 的修改自动回滚
    async with session_factory() as session:
        yield SqlAlchemyUnitOfWork(session)


async def get_cache(request: Request) -> CacheStore:
    return request.app.state.cache


async def get_task_queue(request: Request) -> TaskQueue:
    return request.app.state.task_queue


async def get_http_client(request: Request) -> httpx.AsyncClient:
    return request.app.state.http_client


SettingsDep = Annotated[Settings, Depends(get_settings)]
UoWDep = Annotated[UnitOfWork, Depends(get_uow)]
CacheDep = Annotated[CacheStore, Depends(get_cache)]
TaskQueueDep = Annotated[TaskQueue, Depends(get_task_queue)]
HttpClientDep = Annotated[httpx.AsyncClient, Depends(get_http_client)]


async def get_language_model(
    http: HttpClientDep, settings: SettingsDep
) -> LanguageModel:
    return OpenAICompatibleLLM(http, settings.llm)


LanguageModelDep = Annotated[LanguageModel, Depends(get_language_model)]


# ---------- 业务服务 ----------


async def get_auth_service(
    request: Request, uow: UoWDep, tasks: TaskQueueDep
) -> AuthService:
    state = request.app.state
    return AuthService(uow, state.password_hasher, state.token_service, tasks)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


async def get_item_service(
    uow: UoWDep, cache: CacheDep, settings: SettingsDep
) -> ItemService:
    return ItemService(uow, cache, settings.cache.item_ttl)


ItemServiceDep = Annotated[ItemService, Depends(get_item_service)]


# [scaffold:service-dependencies] fastapi-scaffold add 在此行之前插入新服务依赖，勿删除


# ---------- 认证 ----------

_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    auth: AuthServiceDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise AuthenticationError("缺少访问令牌")
    return await auth.authenticate(credentials.credentials)


CurrentUserDep = Annotated[User, Depends(get_current_user)]


# ---------- 通用参数 ----------


@dataclass(slots=True)
class PageParams:
    page: Annotated[int, Query(ge=1, description="页码，从 1 开始")] = 1
    page_size: Annotated[int, Query(ge=1, le=100, description="每页条数")] = 20


PageParamsDep = Annotated[PageParams, Depends()]
