"""示例业务接口：物品 CRUD。新增业务模块时复制本文件。"""

from typing import Annotated

from fastapi import APIRouter, Path, status

from src.api.dependencies import ItemServiceDep, PageParamsDep
from src.api.responses import ApiResponse
from src.application.dto.common import Page
from src.application.dto.items import ItemCreate, ItemOut, ItemUpdate

router = APIRouter(prefix="/items", tags=["示例：物品"])

ItemIdPath = Annotated[str, Path(min_length=1, max_length=36, description="物品 ID")]


@router.get(
    "",
    summary="分页查询物品",
    description=(
        "按创建时间倒序返回物品列表。"
        "page 从 1 开始，page_size 最大 100，超出范围返回 422。"
    ),
)
async def list_items(
    service: ItemServiceDep, paging: PageParamsDep
) -> ApiResponse[Page[ItemOut]]:
    page = await service.list(page=paging.page, page_size=paging.page_size)
    return ApiResponse(data=page)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="创建物品",
    description="创建一个物品并返回创建结果；名称不能为空，超出长度限制返回 422。",
)
async def create_item(
    body: ItemCreate, service: ItemServiceDep
) -> ApiResponse[ItemOut]:
    return ApiResponse(data=await service.create(body))


@router.get(
    "/{item_id}",
    summary="物品详情",
    description="返回单个物品；物品不存在返回 404。",
)
async def get_item(
    item_id: ItemIdPath, service: ItemServiceDep
) -> ApiResponse[ItemOut]:
    return ApiResponse(data=await service.get(item_id))


@router.patch(
    "/{item_id}",
    summary="更新物品",
    description=(
        "只修改请求中传入的字段，未传的字段保持不变。"
        "物品不存在返回 404。"
    ),
)
async def update_item(
    item_id: ItemIdPath, body: ItemUpdate, service: ItemServiceDep
) -> ApiResponse[ItemOut]:
    return ApiResponse(data=await service.update(item_id, body))


@router.delete(
    "/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除物品",
    description="删除物品，成功返回 204 且无响应体；物品不存在返回 404。",
)
async def delete_item(item_id: ItemIdPath, service: ItemServiceDep) -> None:
    await service.delete(item_id)
