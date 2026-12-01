"""物品查询接口。"""

from typing import Annotated

from fastapi import APIRouter, Query

from src.api.dependencies import ItemServiceDep
from src.api.responses import ApiResponse
from src.application.dto.items import ItemOut, ItemQuery

# [scaffold:no-db-module:item]
router = APIRouter(prefix="/items", tags=["物品"])


@router.get(
    "",
    summary="查询物品",
    description="按关键词从上游查询物品。未配置上游返回 503；上游请求失败或响应无效返回 502。",
)
async def search_items(
    query: Annotated[ItemQuery, Query()], service: ItemServiceDep
) -> ApiResponse[ItemOut]:
    return ApiResponse(data=await service.search(query))
