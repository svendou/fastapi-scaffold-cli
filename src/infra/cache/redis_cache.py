"""Redis 缓存：实现 application.ports.CacheStore，值以 JSON 存储。

缓存是尽力而为的：Redis 故障时 get 返回 None、set/delete 静默失败并记录日志，
业务请求回落到数据库，而不是直接 500。
"""

import json
from typing import Any

from loguru import logger
from redis.asyncio import Redis
from redis.exceptions import RedisError


class RedisCache:
    def __init__(self, client: Redis, *, namespace: str = "cache") -> None:
        self._client = client
        self._ns = namespace

    def _key(self, key: str) -> str:
        return f"{self._ns}:{key}"

    async def get(self, key: str) -> Any | None:
        try:
            raw = await self._client.get(self._key(key))
        except RedisError as exc:
            logger.warning("缓存读取失败 key={} err={}", key, exc)
            return None
        return None if raw is None else json.loads(raw)

    async def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        payload = json.dumps(value, ensure_ascii=False)
        try:
            await self._client.set(self._key(key), payload, ex=ttl)
        except RedisError as exc:
            logger.warning("缓存写入失败 key={} err={}", key, exc)

    async def delete(self, *keys: str) -> None:
        if not keys:
            return
        try:
            await self._client.delete(*(self._key(k) for k in keys))
        except RedisError as exc:
            # 失效失败意味着可能读到旧数据，用 error 级别提醒；TTL 兜底最终一致
            logger.error("缓存失效失败 keys={} err={}", keys, exc)

    async def ping(self) -> bool:
        try:
            return bool(await self._client.ping())
        except RedisError:
            return False
