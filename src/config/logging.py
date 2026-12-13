"""日志：loguru 统一接管标准库 logging（uvicorn / sqlalchemy），自动附带 request_id。"""

import logging
import sys
from contextvars import ContextVar
from typing import Any

from loguru import logger

from src.config.settings import LoggingSettings

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

_TEXT_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | <level>{level: <8}</level> | "
    "<cyan>{name}:{line}</cyan> | rid={extra[request_id]} | {message}"
)
_INTERCEPTED_LOGGERS = (
    "uvicorn",
    "uvicorn.error",
    "uvicorn.access",
    "fastapi",
    "sqlalchemy.engine",
    "alembic",
)


class InterceptHandler(logging.Handler):
    """把标准库 logging 的记录转发给 loguru。"""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level: str | int = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        frame, depth = logging.currentframe(), 2
        while frame is not None and frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back
            depth += 1
        logger.opt(depth=depth, exception=record.exc_info).log(
            level, record.getMessage()
        )


def _inject_request_id(record: Any) -> None:
    record["extra"]["request_id"] = request_id_ctx.get()


def setup_logging(settings: LoggingSettings) -> None:
    logger.remove()
    logger.configure(patcher=_inject_request_id)

    if settings.json_format:
        logger.add(sys.stdout, level=settings.level, serialize=True)
    else:
        logger.add(sys.stdout, level=settings.level, format=_TEXT_FORMAT)

    if settings.file_path:
        logger.add(
            settings.file_path,
            level=settings.level,
            format=_TEXT_FORMAT,
            serialize=settings.json_format,
            rotation=settings.rotation,
            retention=settings.retention,
            enqueue=True,  # 多进程安全写文件
        )

    stdlib_level = logger.level(settings.level).no
    handler = InterceptHandler()
    handler.setLevel(stdlib_level)
    logging.basicConfig(handlers=[handler], level=stdlib_level, force=True)
    for name in _INTERCEPTED_LOGGERS:
        std_logger = logging.getLogger(name)
        std_logger.handlers = [handler]
        std_logger.propagate = False
