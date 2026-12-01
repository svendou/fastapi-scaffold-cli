"""物品查询的输入和输出。"""

from typing import Annotated

from pydantic import BaseModel, Field


class ItemQuery(BaseModel):
    keyword: Annotated[str, Field(min_length=1, max_length=100, description="查询关键词")]


class ItemOut(BaseModel):
    name: Annotated[str, Field(description="上游返回的物品名称")]
