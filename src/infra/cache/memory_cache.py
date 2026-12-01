"""进程内缓存：仅用于 redis.enabled=false 的本地开发与测试，多 worker 之间不共享。"""

import json
import time
from typing import Any


class MemoryCache:
    def __init__(self, max_entries: int = 10_000) -> None:
        self._data: dict[str, tuple[str, float | None]] = {}
        self._max_entries = max_entries

    async def get(self, key: str) -> Any | None:
        entry = self._data.get(key)
        if entry is None:
            return None
        payload, expires_at = entry
        if expires_at is not None and expires_at < time.monotonic():
            self._data.pop(key, None)
            return None
        return json.loads(payload)

    async def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        if len(self._data) >= self._max_entries:
            self._data.pop(next(iter(self._data)))  # 简单 FIFO 淘汰，防止无限增长
        expires_at = time.monotonic() + ttl if ttl else None
        # 与 Redis 实现保持一致：存 JSON，保证可序列化约束在测试中同样生效
        self._data[key] = (json.dumps(value, ensure_ascii=False), expires_at)

    async def delete(self, *keys: str) -> None:
        for key in keys:
            self._data.pop(key, None)

    async def ping(self) -> bool:
        return True
