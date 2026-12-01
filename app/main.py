"""应用入口：create_app() 装配 FastAPI；main() 按 settings.server 启动 uvicorn。

本地与容器使用同一启动方式：python -m app.main
（也可用 FastAPI CLI：fastapi dev / fastapi run，入口见 pyproject 的 [tool.fastapi]）
"""

import sys
from pathlib import Path

# PyCharm “运行当前文件”时补全项目根目录到导入路径
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api.errors import register_exception_handlers
from app.api.lifespan import lifespan
from app.api.middleware import RateLimitMiddleware, RequestContextMiddleware
from app.api.router import api_router
from app.api.routers.health import router as health_router
from app.config.logging import setup_logging
from app.config.settings import Settings, get_settings

SRC_DIR = Path(__file__).resolve().parent


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.logging)

    docs = settings.app.docs_enabled
    app = FastAPI(
        title=settings.app.name,
        version=settings.app.version,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
        max_body_size=settings.app.max_body_size,
    )
    app.state.settings = settings

    # 中间件：后添加的在外层。执行顺序：RequestContext → CORS → RateLimit → GZip → 路由
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(RateLimitMiddleware, settings=settings.rate_limit)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials="*" not in settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(api_router)
    return app


app = create_app()


def main() -> None:
    settings = get_settings()
    server = settings.server
    uvicorn.run(
        "app.main:app",
        host=server.host,
        port=server.port,
        reload=server.reload,
        reload_dirs=[str(SRC_DIR)] if server.reload else None,
        workers=None if server.reload else server.workers,
        backlog=server.backlog,
        limit_concurrency=server.limit_concurrency,
        limit_max_requests=server.limit_max_requests,
        timeout_keep_alive=server.timeout_keep_alive,
        timeout_graceful_shutdown=server.timeout_graceful_shutdown,
        proxy_headers=server.proxy_headers,
        forwarded_allow_ips=server.forwarded_allow_ips,
        access_log=server.access_log,
        log_level=settings.logging.level.lower(),
        log_config=None,  # 交给 loguru 接管，避免 uvicorn 覆盖日志配置
        server_header=False,
    )


if __name__ == "__main__":
    main()
