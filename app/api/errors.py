"""异常 → HTTP 响应映射。业务层只抛 AppError，状态码在这里集中决定。"""

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.application.errors import (
    AppError,
    AuthenticationError,
    ConflictError,
    FeatureDisabledError,
    IntegrationError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from app.config.logging import request_id_ctx

_STATUS_BY_ERROR: dict[type[AppError], int] = {
    NotFoundError: status.HTTP_404_NOT_FOUND,
    ConflictError: status.HTTP_409_CONFLICT,
    InvalidInputError: status.HTTP_422_UNPROCESSABLE_CONTENT,
    AuthenticationError: status.HTTP_401_UNAUTHORIZED,
    PermissionDeniedError: status.HTTP_403_FORBIDDEN,
    IntegrationError: status.HTTP_502_BAD_GATEWAY,
    FeatureDisabledError: status.HTTP_503_SERVICE_UNAVAILABLE,
}


def error_payload(code: str, message: str, details: Any = None) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "request_id": request_id_ctx.get(),
        "details": details,
    }


def _status_for(exc: AppError) -> int:
    for error_type, status_code in _STATUS_BY_ERROR.items():
        if isinstance(exc, error_type):
            return status_code
    return status.HTTP_400_BAD_REQUEST


async def app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101 - 由注册类型保证
    status_code = _status_for(exc)
    log = logger.error if status_code >= 500 else logger.info
    log(
        "业务异常 {} {} → {} {}",
        request.method,
        request.url.path,
        exc.code,
        exc.message,
    )
    headers = {"WWW-Authenticate": "Bearer"} if status_code == 401 else None
    return JSONResponse(
        status_code=status_code,
        content=error_payload(exc.code, exc.message, jsonable_encoder(exc.details)),
        headers=headers,
    )


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(f"HTTP_{exc.status_code}", str(exc.detail)),
        headers=exc.headers,
    )


async def validation_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=error_payload(
            "VALIDATION_ERROR", "请求参数校验失败", jsonable_encoder(exc.errors())
        ),
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    # 未捕获异常由 RequestContextMiddleware 兜底，保证响应仍带 X-Request-ID
