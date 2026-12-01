"""Alembic 迁移环境（异步引擎）。数据库地址来自应用配置，也可用 -x url=... 临时覆盖。"""

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

import app.infra.db.models  # noqa: F401 - 导入即注册全部模型到 Base.metadata
from alembic import context
from app.config.settings import get_settings
from app.infra.db.base import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _database_url() -> str:
    override = context.get_x_argument(as_dictionary=True).get("url")
    if override:
        return override
    database = get_settings().database
    if not database.enabled or database.url is None:
        raise SystemExit(
            "数据库未启用：在 config.toml 的 [database] 中设置 enabled = true，并在 .env 中填写 DATABASE__URL，"
            "或用 alembic -x url=... 临时指定"
        )
    return database.url.get_secret_value()


def _configure(connection: Connection | None = None, url: str | None = None) -> None:
    db_url = str(connection.engine.url) if connection is not None else (url or "")
    context.configure(
        connection=connection,
        url=url if connection is None else None,
        target_metadata=target_metadata,
        compare_type=True,
        # SQLite 不支持大多数 ALTER，需要批处理模式
        render_as_batch=db_url.startswith("sqlite"),
        literal_binds=connection is None,
    )


def run_migrations_offline() -> None:
    _configure(url=_database_url())
    with context.begin_transaction():
        context.run_migrations()


def _run_sync_migrations(connection: Connection) -> None:
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(_database_url(), poolclass=pool.NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(_run_sync_migrations)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
