"""业务异常体系。

只描述“发生了什么业务错误”，不包含 HTTP 状态码；
状态码映射由 app/api/errors.py 负责，业务层因此不依赖 Web 框架。
"""

from typing import Any


class AppError(Exception):
    code: str = "APP_ERROR"
    default_message: str = "业务处理失败"

    def __init__(self, message: str | None = None, *, details: Any = None) -> None:
        self.message = message or self.default_message
        self.details = details
        super().__init__(self.message)


class NotFoundError(AppError):
    code = "NOT_FOUND"
    default_message = "资源不存在"


class ConflictError(AppError):
    code = "CONFLICT"
    default_message = "资源已存在或状态冲突"


class InvalidInputError(AppError):
    code = "INVALID_INPUT"
    default_message = "请求参数不合法"


class AuthenticationError(AppError):
    code = "AUTHENTICATION_FAILED"
    default_message = "认证失败"


class PermissionDeniedError(AppError):
    code = "PERMISSION_DENIED"
    default_message = "无操作权限"


class FeatureDisabledError(AppError):
    """依赖的基础设施（数据库 / Redis 等）在配置中未启用。"""

    code = "FEATURE_DISABLED"
    default_message = "所需功能未启用"


class IntegrationError(AppError):
    code = "INTEGRATION_ERROR"
    default_message = "上游服务调用失败"
