"""示例业务用例：物品 CRUD。新业务模块参照此文件编写。"""

from src.application.dto.common import Page
from src.application.dto.items import ItemCreate, ItemOut, ItemUpdate
from src.application.errors import NotFoundError
from src.application.ports import UnitOfWork
from src.domain.entities.item import Item


class ItemService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def create(self, data: ItemCreate) -> ItemOut:
        item = await self._uow.items.add(
            Item(name=data.name, description=data.description)
        )
        await self._uow.commit()
        return ItemOut.model_validate(item)

    async def get(self, item_id: str) -> ItemOut:
        return ItemOut.model_validate(await self._load(item_id))

    async def list(self, *, page: int, page_size: int) -> Page[ItemOut]:
        items = await self._uow.items.list(
            offset=(page - 1) * page_size, limit=page_size
        )
        total = await self._uow.items.count()
        return Page(
            items=[ItemOut.model_validate(i) for i in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def update(self, item_id: str, data: ItemUpdate) -> ItemOut:
        item = await self._load(item_id)
        if data.name is not None:
            item.name = data.name
        if "description" in data.model_fields_set:
            item.description = data.description
        item = await self._uow.items.update(item)
        await self._uow.commit()
        return ItemOut.model_validate(item)

    async def delete(self, item_id: str) -> None:
        await self._load(item_id)
        await self._uow.items.delete(item_id)
        await self._uow.commit()

    async def _load(self, item_id: str) -> Item:
        item = await self._uow.items.get(item_id)
        if item is None:
            raise NotFoundError("物品不存在")
        return item
