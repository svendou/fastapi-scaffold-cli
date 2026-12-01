"""ORM 模型注册表：新增模型必须在此导入，Alembic autogenerate 才能发现。

`fastapi-scaffold add` 会自动在此注册；手动新增模型时在下面加一行
`from src.infra.db.models.xxx import XxxModel  # noqa: F401`。
"""
