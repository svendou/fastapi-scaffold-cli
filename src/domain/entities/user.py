"""用户实体：纯 Python，不依赖 ORM / 框架。"""

from dataclasses import dataclass, field
from datetime import datetime
from uuid import uuid4


@dataclass(slots=True, kw_only=True)
class User:
    username: str
    email: str
    hashed_password: str
    id: str = field(default_factory=lambda: str(uuid4()))
    is_active: bool = True
    is_superuser: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def can_login(self) -> bool:
        return self.is_active
