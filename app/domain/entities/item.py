"""示例业务实体：物品。新业务实体参照此文件编写。"""

from dataclasses import dataclass, field
from datetime import datetime
from uuid import uuid4


@dataclass(slots=True, kw_only=True)
class Item:
    owner_id: str
    name: str
    description: str | None = None
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def is_owned_by(self, user_id: str) -> bool:
        return self.owner_id == user_id
