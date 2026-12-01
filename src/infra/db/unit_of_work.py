"""SQLAlchemy 工作单元：聚合本次事务内的所有仓储，实现 application.ports.UnitOfWork。"""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.errors import ConflictError
from src.infra.repositories.items import SqlItemRepository
from src.infra.repositories.users import SqlUserRepository


class SqlAlchemyUnitOfWork:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.users = SqlUserRepository(session)
        self.items = SqlItemRepository(session)
        # [scaffold:repositories] fastapi-scaffold add 在此行之前注册新仓储（同步 UnitOfWork 协议），勿删除

    async def commit(self) -> None:
        try:
            await self.session.commit()
        except IntegrityError as exc:
            # 并发场景下唯一约束冲突兜底，转为业务异常
            await self.session.rollback()
            raise ConflictError("数据冲突：违反唯一性或关联约束") from exc

    async def rollback(self) -> None:
        await self.session.rollback()
