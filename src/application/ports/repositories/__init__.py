"""工作单元端口：声明事务操作和用例可访问的仓储。

每个业务模块的仓储协议放在同名文件中，具体实现位于 infra。
"""

from typing import Protocol


class UnitOfWork(Protocol):
    """一次请求一个事务边界。写操作必须显式 commit，未提交的修改在请求结束时回滚。"""

    # [scaffold:uow-attributes] 数据库模块工作单元属性注册点，勿删除

    async def commit(self) -> None: ...
    async def rollback(self) -> None: ...
