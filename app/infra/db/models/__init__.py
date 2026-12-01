"""ORM 模型注册表：新增模型必须在此导入，Alembic autogenerate 才能发现。"""

from app.infra.db.models.item import ItemModel  # noqa: F401
from app.infra.db.models.user import UserModel  # noqa: F401
