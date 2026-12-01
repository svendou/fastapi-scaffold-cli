"""认证用例：注册、登录、刷新令牌、解析当前用户。"""

from loguru import logger

from app.application.dto.auth import (
    LoginRequest,
    RegisterRequest,
    TokenPair,
    UserOut,
)
from app.application.errors import AuthenticationError, ConflictError
from app.application.ports import (
    PasswordHasher,
    TaskQueue,
    TokenService,
    TokenType,
    UnitOfWork,
)
from app.domain.entities.user import User


class AuthService:
    def __init__(
        self,
        uow: UnitOfWork,
        hasher: PasswordHasher,
        tokens: TokenService,
        tasks: TaskQueue,
    ) -> None:
        self._uow = uow
        self._hasher = hasher
        self._tokens = tokens
        self._tasks = tasks

    async def register(self, data: RegisterRequest) -> UserOut:
        if await self._uow.users.get_by_email(data.email):
            raise ConflictError("邮箱已被注册")
        if await self._uow.users.get_by_username(data.username):
            raise ConflictError("用户名已被使用")

        user = await self._uow.users.add(
            User(
                username=data.username,
                email=data.email,
                hashed_password=await self._hasher.hash(data.password),
            )
        )
        await self._uow.commit()

        # 副作用放在提交之后，且失败不影响主流程
        try:
            await self._tasks.enqueue(
                "send_welcome_email", email=user.email, username=user.username
            )
        except Exception:
            logger.exception("欢迎邮件任务投递失败 user_id={}", user.id)
        return UserOut.model_validate(user)

    async def login(self, data: LoginRequest) -> TokenPair:
        user = await self._uow.users.get_by_email(data.email)
        if user is None or not await self._hasher.verify(
            data.password, user.hashed_password
        ):
            raise AuthenticationError("邮箱或密码错误")
        if not user.can_login:
            raise AuthenticationError("账号已停用")
        return self._issue(user)

    async def refresh(self, refresh_token: str) -> TokenPair:
        user = await self._resolve(refresh_token, "refresh")
        return self._issue(user)

    async def authenticate(self, access_token: str) -> User:
        return await self._resolve(access_token, "access")

    async def _resolve(self, token: str, token_type: TokenType) -> User:
        user_id = self._tokens.decode(token, token_type)
        if user_id is None:
            raise AuthenticationError("令牌无效或已过期")
        user = await self._uow.users.get(user_id)
        if user is None or not user.can_login:
            raise AuthenticationError("用户不存在或已停用")
        return user

    def _issue(self, user: User) -> TokenPair:
        return TokenPair(
            access_token=self._tokens.create_access_token(user.id),
            refresh_token=self._tokens.create_refresh_token(user.id),
        )
