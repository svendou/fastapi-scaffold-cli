"""安全相关端口：密码哈希、令牌签发。"""

from typing import Literal, Protocol

TokenType = Literal["access", "refresh"]


class PasswordHasher(Protocol):
    # 哈希是 CPU 密集操作，实现方需放到线程池执行，避免阻塞事件循环
    async def hash(self, password: str) -> str: ...
    async def verify(self, password: str, hashed: str) -> bool: ...


class TokenService(Protocol):
    def create_access_token(self, subject: str) -> str: ...
    def create_refresh_token(self, subject: str) -> str: ...
    def decode(self, token: str, expected_type: TokenType) -> str | None:
        """校验通过返回 subject（用户 ID），否则返回 None。"""
        ...
