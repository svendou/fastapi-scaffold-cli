"""用户仓储：ORM 模型 ↔ 领域实体 的转换只发生在这一层。"""

from sqlalchemy import select

from app.domain.entities.user import User
from app.infra.db.models.user import UserModel
from app.infra.repositories.base import SqlRepository


def _to_entity(model: UserModel) -> User:
    return User(
        id=model.id,
        username=model.username,
        email=model.email,
        hashed_password=model.hashed_password,
        is_active=model.is_active,
        is_superuser=model.is_superuser,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


class SqlUserRepository(SqlRepository):
    async def get(self, user_id: str) -> User | None:
        model = await self.session.get(UserModel, user_id)
        return _to_entity(model) if model else None

    async def get_by_email(self, email: str) -> User | None:
        model = await self.session.scalar(
            select(UserModel).where(UserModel.email == email)
        )
        return _to_entity(model) if model else None

    async def get_by_username(self, username: str) -> User | None:
        model = await self.session.scalar(
            select(UserModel).where(UserModel.username == username)
        )
        return _to_entity(model) if model else None

    async def add(self, user: User) -> User:
        model = UserModel(
            id=user.id,
            username=user.username,
            email=user.email,
            hashed_password=user.hashed_password,
            is_active=user.is_active,
            is_superuser=user.is_superuser,
        )
        self.session.add(model)
        await self.flush_and_refresh(model)
        return _to_entity(model)
