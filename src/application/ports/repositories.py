"""仓储与工作单元端口：业务层只依赖这些协议，具体实现在 src/infra。

新增业务模块用 `fastapi-scaffold add`，会在下面两个锚点处自动注册；也可以手动添加（见 AGENTS.md）。
"""

from typing import Protocol


# [scaffold:repository-protocols] fastapi-scaffold add 在此行之前插入新仓储协议，勿删除
class UnitOfWork(Protocol):
    """一次请求一个事务边界。写操作必须显式 commit，未提交的修改在请求结束时回滚。"""

    # [scaffold:uow-attributes] fastapi-scaffold add 在此行之前插入新仓储属性，勿删除

    async def commit(self) -> None: ...
    async def rollback(self) -> None: ...
