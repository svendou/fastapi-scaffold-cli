"""示例业务仓储：物品。"""

from sqlalchemy import delete, func, select

from app.application.errors import NotFoundError
from app.domain.entities.item import Item
from app.infra.db.models.item import ItemModel
from app.infra.repositories.base import SqlRepository


def _to_entity(model: ItemModel) -> Item:
    return Item(
        id=model.id,
        owner_id=model.owner_id,
        name=model.name,
        description=model.description,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


class SqlItemRepository(SqlRepository):
    async def get(self, item_id: str) -> Item | None:
        model = await self.session.get(ItemModel, item_id)
        return _to_entity(model) if model else None

    async def list_by_owner(
        self, owner_id: str, *, offset: int, limit: int
    ) -> list[Item]:
        result = await self.session.scalars(
            select(ItemModel)
            .where(ItemModel.owner_id == owner_id)
            .order_by(ItemModel.created_at.desc(), ItemModel.id)
            .offset(offset)
            .limit(limit)
        )
        return [_to_entity(m) for m in result]

    async def count_by_owner(self, owner_id: str) -> int:
        count = await self.session.scalar(
            select(func.count())
            .select_from(ItemModel)
            .where(ItemModel.owner_id == owner_id)
        )
        return count or 0

    async def add(self, item: Item) -> Item:
        model = ItemModel(
            id=item.id,
            owner_id=item.owner_id,
            name=item.name,
            description=item.description,
        )
        self.session.add(model)
        await self.flush_and_refresh(model)
        return _to_entity(model)

    async def update(self, item: Item) -> Item:
        model = await self.session.get(ItemModel, item.id)
        if model is None:
            raise NotFoundError("物品不存在")
        model.name = item.name
        model.description = item.description
        await self.flush_and_refresh(model)
        return _to_entity(model)

    async def delete(self, item_id: str) -> None:
        await self.session.execute(delete(ItemModel).where(ItemModel.id == item_id))
