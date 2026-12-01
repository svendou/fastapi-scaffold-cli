"""滑动窗口限流器：Redis 实现（多实例共享）与内存实现（单进程降级）。"""

import time
from collections import deque
from typing import Protocol
from uuid import uuid4

from redis.asyncio import Redis


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """记录一次请求，返回 (是否放行, 剩余次数)。"""
        ...


class RedisRateLimiter:
    def __init__(self, client: Redis) -> None:
        self._client = client

    async def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        redis_key = f"ratelimit:{key}"
        now = time.time()
        async with self._client.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(redis_key, 0, now - window_seconds)
            # 成员必须唯一，否则同一秒内的多次请求会被合并计数
            pipe.zadd(redis_key, {f"{now}:{uuid4().hex}": now})
            pipe.zcard(redis_key)
            pipe.expire(redis_key, window_seconds)
            _, _, count, _ = await pipe.execute()
        return count <= limit, max(0, limit - count)


class MemoryRateLimiter:
    def __init__(self, max_keys: int = 50_000) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._max_keys = max_keys

    async def hit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        if key not in self._hits and len(self._hits) >= self._max_keys:
            self._hits.clear()  # 防止被大量伪造 key 撑爆内存
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - window_seconds:
            hits.popleft()
        hits.append(now)
        count = len(hits)
        return count <= limit, max(0, limit - count)
