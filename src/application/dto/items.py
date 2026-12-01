"""示例业务 DTO：物品。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100, description="物品名称")
    description: str | None = Field(
        default=None, max_length=500, description="物品描述，可不填"
    )


class ItemUpdate(BaseModel):
    name: str | None = Field(
        default=None, min_length=1, max_length=100, description="新名称，不传则不修改"
    )
    description: str | None = Field(
        default=None,
        max_length=500,
        description="新描述，不传则不修改；传 null 表示清空",
    )


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    owner_id: str
    name: str
    description: str | None
    created_at: datetime
    updated_at: datetime
