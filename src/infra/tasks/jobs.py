"""后台任务函数。签名固定为 (ctx, **kwargs)，同时被 ARQ worker 与本地队列复用。

新增任务：在此定义函数并加入 JOBS，业务层通过 TaskQueue.enqueue("函数名", ...) 投递。
"""

from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger


async def send_welcome_email(ctx: dict[str, Any], *, email: str, username: str) -> None:
    # 示例：替换为真实邮件发送逻辑
    logger.info("发送欢迎邮件 → {} ({})", email, username)


JobFunc = Callable[..., Awaitable[Any]]
JOBS: list[JobFunc] = [send_welcome_email]
