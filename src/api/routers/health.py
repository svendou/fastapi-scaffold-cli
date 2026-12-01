"""健康检查：live 只看进程存活（给重启策略用），ready 检查依赖（给负载均衡/部署用）。"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy import text

router = APIRouter(prefix="/health", tags=["运维"])


@router.get(
    "/live",
    summary="存活探针",
    description="只检查进程是否在响应，不访问数据库和 Redis。供容器重启策略使用。",
)
async def liveness() -> dict[str, str]:
    return {"status": "alive"}


@router.get(
    "/ready",
    summary="就绪探针",
    description=(
        "检查已启用的依赖（数据库、Redis）是否可用，全部可用返回 200，任一不可用返回 503；"
        "未启用的依赖不检查。响应体的 checks 字段给出各依赖的状态。供负载均衡和部署脚本使用。"
    ),
)
async def readiness(request: Request) -> JSONResponse:
    state = request.app.state
    checks: dict[str, bool] = {}

    if state.engine is not None:  # 数据库未启用时不检查
        try:
            async with state.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            checks["database"] = True
        except Exception as exc:
            logger.warning("就绪检查：数据库不可用 {}", exc)
            checks["database"] = False

    if state.redis is not None:  # Redis 未启用时不检查
        try:
            checks["redis"] = bool(await state.redis.ping())
        except Exception as exc:
            logger.warning("就绪检查：Redis 不可用 {}", exc)
            checks["redis"] = False

    ready = all(checks.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "unavailable", "checks": checks},
    )
