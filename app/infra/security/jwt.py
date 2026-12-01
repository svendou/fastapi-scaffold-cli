"""JWT 令牌（PyJWT）：实现 application.ports.TokenService。"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt

from app.application.ports import TokenType
from app.config.settings import AuthSettings


class JwtTokenService:
    def __init__(self, settings: AuthSettings) -> None:
        self._secret = settings.secret_key.get_secret_value()
        self._algorithm = settings.algorithm
        self._access_ttl = timedelta(minutes=settings.access_token_expire_minutes)
        self._refresh_ttl = timedelta(days=settings.refresh_token_expire_days)

    def _encode(self, subject: str, token_type: TokenType, ttl: timedelta) -> str:
        now = datetime.now(UTC)
        payload = {
            "sub": subject,
            "type": token_type,
            "jti": uuid4().hex,  # 预留：可在 Redis 维护黑名单实现令牌吊销
            "iat": now,
            "exp": now + ttl,
        }
        return jwt.encode(payload, self._secret, algorithm=self._algorithm)

    def create_access_token(self, subject: str) -> str:
        return self._encode(subject, "access", self._access_ttl)

    def create_refresh_token(self, subject: str) -> str:
        return self._encode(subject, "refresh", self._refresh_ttl)

    def decode(self, token: str, expected_type: TokenType) -> str | None:
        try:
            payload = jwt.decode(
                token,
                self._secret,
                algorithms=[self._algorithm],
                options={"require": ["sub", "exp", "type"]},
            )
        except jwt.PyJWTError:
            return None
        if payload.get("type") != expected_type:
            return None
        return str(payload["sub"])
