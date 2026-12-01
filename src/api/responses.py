"""统一响应体。成功：{"code": "OK", ...}；失败：{"code": "<错误码>", ...}，code 始终为字符串。"""

from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    code: str = "OK"
    message: str = "success"
    data: T


class ErrorResponse(BaseModel):
    code: str
    message: str
    request_id: str
    details: Any = None
