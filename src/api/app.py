"""FastAPI 应用工厂：接收配置并装配中间件、路由与应用生命周期。"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from src.api.errors import register_exception_handlers
from src.api.lifespan import lifespan
from src.api.middleware import RequestContextMiddleware, UnhandledExceptionMiddleware
from src.api.router import api_router
from src.api.routers.health import router as health_router
from src.config.logging import setup_logging
from src.config.settings import Settings, get_settings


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

    # 中间件：后添加的在外层。执行顺序：RequestContext → CORS → UnhandledException → GZip → 路由
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(UnhandledExceptionMiddleware)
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
