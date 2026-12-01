"""命令行入口：fastapi-scaffold new <目录> [选项]"""

import argparse
import sys
from pathlib import Path

from fastapi_scaffold_cli import __version__
from fastapi_scaffold_cli.generator import (
    GenerateError,
    ProjectOptions,
    find_template_dir,
    generate,
)
from fastapi_scaffold_cli.module_generator import add_module, build_names


def _default_title(name: str) -> str:
    return " ".join(part.capitalize() for part in name.split("-"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fastapi-scaffold",
        description="生成 FastAPI 大型项目（分层架构 / PostgreSQL / Redis / ARQ / JWT / Docker 部署）",
    )
    parser.add_argument(
        "-V", "--version", action="version", version=f"%(prog)s {__version__}"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new", help="创建新项目")
    new.add_argument("target", type=Path, help="项目目录，如 ./order-service")
    new.add_argument("--name", help="项目名（小写+连字符），默认取目录名")
    new.add_argument("--title", help="展示名称，默认由项目名生成")
    new.add_argument("--port", type=int, default=18089, help="服务端口，默认 18089")
    new.add_argument("--force", action="store_true", help="目标目录非空时仍然写入")
    new.add_argument("--no-git", action="store_true", help="不初始化 git 仓库")
    new.add_argument("--no-lock", action="store_true", help="不执行 uv lock")

    add = sub.add_parser(
        "add-module",
        help="在已有项目中生成业务模块（实体/DTO/用例/ORM/仓储/路由/迁移/测试）并自动注册",
    )
    add.add_argument("name", help="模块名（复数、小写下划线），如 orders、line_items")
    add.add_argument(
        "--singular", help="单数形式，默认按英文规则推断（推断不了时必填）"
    )
    add.add_argument(
        "--label", help="中文名称，用于文案和 docstring，如 订单；默认用单数英文名"
    )
    add.add_argument(
        "--path", type=Path, default=Path.cwd(), help="项目目录，默认当前目录"
    )
    add.add_argument(
        "--dry-run", action="store_true", help="只检查并列出变更，不写文件"
    )
    add.add_argument("--no-format", action="store_true", help="不调用 ruff 整理格式")

    sub.add_parser("info", help="显示版本与内置模板位置")
    return parser


def _run_add_module(args: argparse.Namespace) -> int:
    names = build_names(args.name, args.singular, args.label)
    result = add_module(
        args.path.resolve(), names, dry_run=args.dry_run, fmt=not args.no_format
    )
    print(
        f"✔ 模块 {names.plural}（实体 {names.pascal}，单数 {names.singular}）"
        + ("将生成：" if args.dry_run else "已生成：")
    )
    print("\n  新增文件：")
    for rel in result.created:
        print(f"    + {rel}")
    print("  注册到已有文件：")
    for rel in result.modified:
        print(f"    ~ {rel}")
    for note in result.notes:
        print(f"  - {note}")
    if not args.dry_run:
        print(
            "\n下一步：\n"
            "  uv run alembic upgrade head   # 建表\n"
            "  uv run pytest                 # 样板测试已一并生成\n"
            f"  接口：/api/v1/{names.plural}（需登录；字段按业务修改 DTO / 模型 / 迁移）"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    # Windows 旧控制台默认 GBK，统一输出 UTF-8 避免中文乱码/报错
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    args = build_parser().parse_args(argv)
    try:
        if args.command == "info":
            print(f"fastapi-scaffold {__version__}\n模板目录：{find_template_dir()}")
            return 0
        if args.command == "add-module":
            return _run_add_module(args)

        target = args.target.resolve()
        name = args.name or target.name.lower().replace("_", "-")
        if not 1 <= args.port <= 65535:
            raise GenerateError("端口必须在 1-65535 之间")
        notes = generate(
            ProjectOptions(
                target=target,
                name=name,
                title=args.title or _default_title(name),
                port=args.port,
                force=args.force,
                git=not args.no_git,
                lock=not args.no_lock,
            )
        )
    except GenerateError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    print(f"✔ 项目 {name} 已创建：{target}")
    for note in notes:
        print(f"  - {note}")
    print(
        "\n下一步：\n"
        f"  cd {target}\n"
        "  uv sync\n"
        "  docker compose up -d postgres redis\n"
        "  uv run alembic upgrade head\n"
        "  uv run python -m src.main\n"
        "\n开发规范见 AGENTS.md（AI 编码助手会自动读取）"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
