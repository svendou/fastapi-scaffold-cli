"""任务队列实现：ARQ（Redis，生产）与本地进程内执行（无 Redis 时降级）。"""

import asyncio
from typing import Any

from arq.connections import ArqRedis
from loguru import logger

from app.infra.tasks.jobs import JobFunc


class ArqTaskQueue:
    def __init__(self, pool: ArqRedis) -> None:
        self._pool = pool

    async def enqueue(self, job_name: str, **kwargs: Any) -> None:
        await self._pool.enqueue_job(job_name, **kwargs)


class LocalTaskQueue:
    """进程内异步执行，进程退出即丢失，只用于开发与测试。"""

    def __init__(self, jobs: list[JobFunc]) -> None:
        self._jobs = {job.__name__: job for job in jobs}
        self._running: set[asyncio.Task[Any]] = set()

    async def enqueue(self, job_name: str, **kwargs: Any) -> None:
        job = self._jobs.get(job_name)
        if job is None:
            raise KeyError(f"未注册的任务: {job_name}")
        task = asyncio.create_task(job({}, **kwargs))
        self._running.add(task)  # 持有引用，防止任务被 GC 提前回收
        task.add_done_callback(self._on_done)

    def _on_done(self, task: asyncio.Task[Any]) -> None:
        self._running.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.opt(exception=task.exception()).error("本地任务执行失败")

    async def drain(self) -> None:
        if self._running:
            await asyncio.gather(*self._running, return_exceptions=True)
