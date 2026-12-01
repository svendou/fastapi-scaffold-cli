"""异步引擎与 Session 工厂。实例由 lifespan 创建并挂到 app.state，关闭时 dispose。"""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config.settings import DatabaseSettings


def create_engine(settings: DatabaseSettings) -> AsyncEngine:
    if settings.url is None:
        raise RuntimeError("数据库地址未配置（.env 中的 DATABASE__URL）")
    url = settings.url.get_secret_value()
    if url.startswith("sqlite"):
        # SQLite 仅用于测试 / 本地体验，不支持连接池参数
        return create_async_engine(url, echo=settings.echo)
    return create_async_engine(
        url,
        echo=settings.echo,
        pool_size=settings.pool_size,
        max_overflow=settings.max_overflow,
        pool_timeout=settings.pool_timeout,
        pool_recycle=settings.pool_recycle,
        pool_pre_ping=True,  # 取连接前探活，防止使用被数据库断开的连接
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
