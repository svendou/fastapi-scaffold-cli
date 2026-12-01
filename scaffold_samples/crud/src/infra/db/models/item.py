"""示例业务表：物品。"""

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.db.base import Base, TimestampMixin


class ItemModel(TimestampMixin, Base):
    __tablename__ = "items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(500))
