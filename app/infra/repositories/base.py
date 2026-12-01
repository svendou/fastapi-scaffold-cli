"""仓储基类：只做持久化 I/O，不含业务规则。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db.base import Base


class SqlRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def flush_and_refresh(self, model: Base) -> None:
        # flush 拿到数据库生成的字段（时间戳等），但不提交事务；提交由 UnitOfWork 负责
        await self.session.flush()
        await self.session.refresh(model)
