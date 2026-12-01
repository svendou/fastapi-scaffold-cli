"""bcrypt 密码哈希：放到线程池执行，避免阻塞事件循环。"""

import bcrypt
from anyio import to_thread


class BcryptPasswordHasher:
    def __init__(self, rounds: int = 12) -> None:
        self._rounds = rounds

    def _hash_sync(self, password: str) -> str:
        return bcrypt.hashpw(password.encode(), bcrypt.gensalt(self._rounds)).decode()

    @staticmethod
    def _verify_sync(password: str, hashed: str) -> bool:
        try:
            return bcrypt.checkpw(password.encode(), hashed.encode())
        except ValueError:
            return False

    async def hash(self, password: str) -> str:
        return await to_thread.run_sync(self._hash_sync, password)

    async def verify(self, password: str, hashed: str) -> bool:
        return await to_thread.run_sync(self._verify_sync, password, hashed)
