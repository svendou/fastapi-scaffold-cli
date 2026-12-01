"""物品查询用例。"""

from src.application.dto.items import ItemOut, ItemQuery
from src.application.ports.items import ItemReader


class ItemService:
    def __init__(self, reader: ItemReader) -> None:
        self.reader = reader

    async def search(self, query: ItemQuery) -> ItemOut:
        return await self.reader.search(query)
