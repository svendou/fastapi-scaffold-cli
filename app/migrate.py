"""数据库迁移入口：python -m app.migrate [--force]

不带参数（deploy.sh 部署时调用）：只有 database.enabled 且 database.migrate_on_deploy 都为 true 才执行，
                                 否则跳过并以 0 退出，保证连接已有线上库时不会被改动表结构
--force（./deploy.sh migrate 手动调用）：只要启用了数据库就执行
"""

import sys
from pathlib import Path

from alembic.config import Config

from alembic import command
from app.config.settings import get_settings

ROOT_DIR = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    force = "--force" in argv
    database = get_settings().database
    if not database.enabled:
        print("database.enabled=false：未启用数据库，跳过迁移")
        return 0
    if not force and not database.migrate_on_deploy:
        print(
            "database.migrate_on_deploy=false：部署时不自动迁移，表结构保持不变"
            "（需要时执行 ./deploy.sh migrate）"
        )
        return 0
    command.upgrade(Config(str(ROOT_DIR / "alembic.ini")), "head")
    print("数据库迁移完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
