"""仓储与工作单元端口：业务层只依赖这些协议，具体实现在 src/infra。

`fastapi-scaffold add --db` 在此声明模块仓储协议和 UnitOfWork 属性。
"""

from typing import Protocol


# [scaffold:repository-protocols] 数据库模块仓储协议注册点，勿删除
class UnitOfWork(Protocol):
    """一次请求一个事务边界。写操作必须显式 commit，未提交的修改在请求结束时回滚。"""

    # [scaffold:uow-attributes] 数据库模块工作单元属性注册点，勿删除

    async def commit(self) -> None: ...
    async def rollback(self) -> None: ...
