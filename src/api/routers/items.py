"""示例业务接口：物品 CRUD。新增业务模块时复制本文件。"""

from typing import Annotated

from fastapi import APIRouter, Path, status

from src.api.dependencies import CurrentUserDep, ItemServiceDep, PageParamsDep
from src.api.responses import ApiResponse
from src.application.dto.common import Page
from src.application.dto.items import ItemCreate, ItemOut, ItemUpdate

router = APIRouter(prefix="/items", tags=["示例：物品"])

ItemIdPath = Annotated[str, Path(min_length=1, max_length=36, description="物品 ID")]


@router.get(
    "",
    summary="分页查询我的物品",
    description=(
        "按创建时间倒序返回当前用户名下的物品。"
        "page 从 1 开始，page_size 最大 100，超出范围返回 422。"
    ),
)
async def list_items(
    user: CurrentUserDep, service: ItemServiceDep, paging: PageParamsDep
) -> ApiResponse[Page[ItemOut]]:
    page = await service.list(user.id, page=paging.page, page_size=paging.page_size)
    return ApiResponse(data=page)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="创建物品",
    description="为当前用户创建一个物品，创建后归属于当前用户。",
)
async def create_item(
    body: ItemCreate, user: CurrentUserDep, service: ItemServiceDep
) -> ApiResponse[ItemOut]:
    return ApiResponse(data=await service.create(user.id, body))


@router.get(
    "/{item_id}",
    summary="物品详情",
    description=(
        "返回单个物品，结果带缓存，更新或删除后自动失效。"
        "不是自己的物品统一返回 404，不暴露资源是否存在。"
    ),
)
async def get_item(
    item_id: ItemIdPath, user: CurrentUserDep, service: ItemServiceDep
) -> ApiResponse[ItemOut]:
    return ApiResponse(data=await service.get(user.id, item_id))


@router.patch(
    "/{item_id}",
    summary="更新物品",
    description=(
        "只修改请求中传入的字段，未传的字段保持不变。"
        "不是自己的物品返回 404；更新成功后该物品的缓存立即失效。"
    ),
)
async def update_item(
    item_id: ItemIdPath, body: ItemUpdate, user: CurrentUserDep, service: ItemServiceDep
) -> ApiResponse[ItemOut]:
    return ApiResponse(data=await service.update(user.id, item_id, body))


@router.delete(
    "/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除物品",
    description="删除物品，成功返回 204 且无响应体；不是自己的物品返回 404。",
)
async def delete_item(
    item_id: ItemIdPath, user: CurrentUserDep, service: ItemServiceDep
) -> None:
    await service.delete(user.id, item_id)
