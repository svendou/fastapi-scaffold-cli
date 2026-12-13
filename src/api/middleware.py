"""纯 ASGI 中间件（比 BaseHTTPMiddleware 更快，且不破坏 contextvars 与流式响应）。"""

import re
import time
from uuid import uuid4

from fastapi.responses import JSONResponse
from loguru import logger
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.api.errors import error_payload
from src.config.logging import request_id_ctx

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class UnhandledExceptionMiddleware:
    """把未捕获异常转换为统一 JSON 响应。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            if response_started:
                raise
            logger.exception("未处理异常 {} {}", scope["method"], scope["path"])
            response = JSONResponse(
                error_payload("INTERNAL_ERROR", "服务器内部错误"), status_code=500
            )
            await response(scope, receive, send)


class RequestContextMiddleware:
    """生成/透传 X-Request-ID，并记录结构化访问日志。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        # 校验外部传入的 ID，防止日志注入
        request_id = incoming if _REQUEST_ID_PATTERN.match(incoming) else uuid4().hex
        started_at = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Process-Time-Ms"] = (
                    f"{(time.perf_counter() - started_at) * 1000:.1f}"
                )
            await send(message)

        token = request_id_ctx.set(request_id)
        try:
            try:
                await self.app(scope, receive, send_wrapper)
            finally:
                logger.info(
                    "{} {} {} {:.1f}ms",
                    scope["method"],
                    scope["path"],
                    status_code,
                    (time.perf_counter() - started_at) * 1000,
                )
        finally:
            request_id_ctx.reset(token)
