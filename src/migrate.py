"""数据库迁移入口：python -m src.migrate [--force]

./deploy.sh migrate 显式传入 --force，使用当前镜像中的迁移升级已启用的数据库。
为兼容旧部署脚本，无参调用直接跳过。
"""

import sys
from pathlib import Path

from alembic.config import Config

from alembic import command
from src.config.settings import get_settings

ROOT_DIR = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("已跳过数据库迁移。需要升级表结构时请手动执行 ./deploy.sh migrate")
        return 0
    if argv != ["--force"]:
        print("用法：python -m src.migrate --force", file=sys.stderr)
        return 2
    database = get_settings().database
    if not database.enabled:
        print("database.enabled=false：未启用数据库，跳过迁移")
        return 0
    command.upgrade(Config(str(ROOT_DIR / "alembic.ini")), "head")
    print("数据库迁移完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
