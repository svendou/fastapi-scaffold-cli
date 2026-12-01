"""纯 ASGI 中间件（比 BaseHTTPMiddleware 更快，且不破坏 contextvars 与流式响应）。"""

import json
import re
import time
from uuid import uuid4

from loguru import logger
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.api.errors import error_payload
from src.config.logging import request_id_ctx

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


async def _send_json(
    send: Send, status: int, body: dict, headers: list[tuple[bytes, bytes]]
) -> None:
    raw = json.dumps(body, ensure_ascii=False).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(raw)).encode()),
                *headers,
            ],
        }
    )
    await send({"type": "http.response.body", "body": raw})


class RequestContextMiddleware:
    """生成/透传 X-Request-ID，记录结构化访问日志，并兜底未捕获异常。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        # 校验外部传入的 ID，防止日志注入
        request_id = incoming if _REQUEST_ID_PATTERN.match(incoming) else uuid4().hex
        request_id_ctx.set(request_id)

        started_at = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Process-Time-Ms"] = (
                    f"{(time.perf_counter() - started_at) * 1000:.1f}"
                )
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            logger.exception("未处理异常 {} {}", scope["method"], scope["path"])
            if response_started:
                raise
            status_code = 500
            await _send_json(
                send,
                500,
                error_payload("INTERNAL_ERROR", "服务器内部错误"),
                [(b"x-request-id", request_id.encode())],
            )
        finally:
            logger.info(
                "{} {} {} {:.1f}ms",
                scope["method"],
                scope["path"],
                status_code,
                (time.perf_counter() - started_at) * 1000,
            )
