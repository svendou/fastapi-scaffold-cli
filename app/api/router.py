"""业务路由汇总：所有业务接口挂在 /api/v1 下。新增模块在此 include。"""

from fastapi import APIRouter

from app.api.routers import auth, items

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(items.router)
# [scaffold:routers] fastapi-scaffold add 在此行之前注册新路由，勿删除
