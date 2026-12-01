"""示例业务用例：物品 CRUD + 读缓存 + 归属校验。新业务模块参照此文件编写。"""

from app.application.dto.common import Page
from app.application.dto.items import ItemCreate, ItemOut, ItemUpdate
from app.application.errors import NotFoundError
from app.application.ports import CacheStore, UnitOfWork
from app.domain.entities.item import Item


class ItemService:
    def __init__(self, uow: UnitOfWork, cache: CacheStore, cache_ttl: int) -> None:
        self._uow = uow
        self._cache = cache
        self._ttl = cache_ttl

    @staticmethod
    def _cache_key(item_id: str) -> str:
        return f"item:{item_id}"

    async def create(self, owner_id: str, data: ItemCreate) -> ItemOut:
        item = await self._uow.items.add(
            Item(owner_id=owner_id, name=data.name, description=data.description)
        )
        await self._uow.commit()
        return ItemOut.model_validate(item)

    async def get(self, owner_id: str, item_id: str) -> ItemOut:
        cached = await self._cache.get(self._cache_key(item_id))
        if cached is not None:
            out = ItemOut.model_validate(cached)
        else:
            out = ItemOut.model_validate(await self._load(item_id))
            await self._cache.set(
                self._cache_key(item_id), out.model_dump(mode="json"), self._ttl
            )
        # 非本人资源统一返回 404，避免泄露资源是否存在
        if out.owner_id != owner_id:
            raise NotFoundError("物品不存在")
        return out

    async def list(self, owner_id: str, *, page: int, page_size: int) -> Page[ItemOut]:
        items = await self._uow.items.list_by_owner(
            owner_id, offset=(page - 1) * page_size, limit=page_size
        )
        total = await self._uow.items.count_by_owner(owner_id)
        return Page(
            items=[ItemOut.model_validate(i) for i in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def update(self, owner_id: str, item_id: str, data: ItemUpdate) -> ItemOut:
        item = await self._load_owned(owner_id, item_id)
        if data.name is not None:
            item.name = data.name
        if "description" in data.model_fields_set:
            item.description = data.description
        item = await self._uow.items.update(item)
        await self._uow.commit()
        await self._cache.delete(self._cache_key(item_id))  # 提交成功后再失效缓存
        return ItemOut.model_validate(item)

    async def delete(self, owner_id: str, item_id: str) -> None:
        await self._load_owned(owner_id, item_id)
        await self._uow.items.delete(item_id)
        await self._uow.commit()
        await self._cache.delete(self._cache_key(item_id))

    async def _load(self, item_id: str) -> Item:
        item = await self._uow.items.get(item_id)
        if item is None:
            raise NotFoundError("物品不存在")
        return item

    async def _load_owned(self, owner_id: str, item_id: str) -> Item:
        item = await self._load(item_id)
        if not item.is_owned_by(owner_id):
            raise NotFoundError("物品不存在")
        return item
