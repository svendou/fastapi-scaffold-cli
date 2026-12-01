"""物品查询端口。"""

from typing import Protocol

from src.application.dto.items import ItemOut, ItemQuery

# [scaffold:no-db-module:item]


class ItemReader(Protocol):
    async def search(self, query: ItemQuery) -> ItemOut: ...
