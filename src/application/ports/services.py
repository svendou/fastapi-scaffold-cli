"""缓存、任务队列、LLM 等外部能力端口。"""

from typing import Any, Protocol


class CacheStore(Protocol):
    """值必须可 JSON 序列化；Pydantic 模型请先 model_dump(mode="json")。"""

    async def get(self, key: str) -> Any | None: ...
    async def set(self, key: str, value: Any, ttl: int | None = None) -> None: ...
    async def delete(self, *keys: str) -> None: ...
    async def ping(self) -> bool: ...


class TaskQueue(Protocol):
    async def enqueue(self, job_name: str, **kwargs: Any) -> None: ...


class LanguageModel(Protocol):
    async def chat(
        self, messages: list[dict[str, str]], *, model: str | None = None
    ) -> str: ...
