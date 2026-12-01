"""认证接口。"""

from fastapi import APIRouter, status

from src.api.dependencies import AuthServiceDep, CurrentUserDep
from src.api.responses import ApiResponse
from src.application.dto.auth import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    summary="注册",
    description=(
        "创建账号，邮箱和用户名必须唯一，重复时返回 409。"
        "密码以 bcrypt 哈希存储；注册成功后会投递欢迎邮件任务，投递失败不影响注册结果。"
    ),
)
async def register(body: RegisterRequest, auth: AuthServiceDep) -> ApiResponse[UserOut]:
    return ApiResponse(data=await auth.register(body))


@router.post(
    "/login",
    summary="登录",
    description=(
        "校验邮箱和密码，返回访问令牌与刷新令牌。"
        "凭证错误或账号已停用返回 401；该接口的限流比全局更严格，见配置 rate_limit.rules。"
    ),
)
async def login(body: LoginRequest, auth: AuthServiceDep) -> ApiResponse[TokenPair]:
    return ApiResponse(data=await auth.login(body))


@router.post(
    "/refresh",
    summary="刷新令牌",
    description=(
        "用刷新令牌换取新的令牌对。"
        "传入访问令牌、已过期或被篡改的令牌返回 401。"
    ),
)
async def refresh(body: RefreshRequest, auth: AuthServiceDep) -> ApiResponse[TokenPair]:
    return ApiResponse(data=await auth.refresh(body.refresh_token))


@router.get(
    "/me",
    summary="当前用户",
    description="返回当前登录用户的基本信息，需要在 Authorization 头中携带 Bearer 访问令牌。",
)
async def me(user: CurrentUserDep) -> ApiResponse[UserOut]:
    return ApiResponse(data=UserOut.model_validate(user))
