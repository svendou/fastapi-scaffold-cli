"""命令行入口：fastapi-scaffold <命令> [参数]。不带任何参数时列出全部命令。"""

import argparse
import os
import sys
from pathlib import Path

from fastapi_scaffold_cli import __version__

OVERVIEW = f"""fastapi-scaffold {__version__} — FastAPI 大型项目脚手架

用法：fastapi-scaffold <命令> [参数]

命令：
  new <目录>        创建新项目
  add [--db] <模块名>  新增业务模块骨架（加 --db 生成数据库层并接入工作单元）
  remove <模块名>   从当前项目删除业务模块，并撤销它的注册
  skills            更新项目 skills/ 下的上游规范（FastAPI 官方 SKILL 等）
  agents            预览或更新项目 AGENTS.md
  update            把 fastapi-scaffold 更新到最新版本
  info              显示版本与内置模板位置

示例：
  fastapi-scaffold new ./order-service
  cd order-service
  fastapi-scaffold add --db orders --label 订单
  fastapi-scaffold remove orders --dry-run
  fastapi-scaffold skills
  fastapi-scaffold update

查看某个命令的全部参数：fastapi-scaffold <命令> --help
"""


def _default_title(name: str) -> str:
    return " ".join(part.capitalize() for part in name.split("-"))


_EXAMPLES = {
    "new": """示例：
  fastapi-scaffold new ./order-service
  fastapi-scaffold new ./order-service --title "订单服务" --port 18090""",
    "add": """示例（在项目根目录执行）：
  fastapi-scaffold add amazon_trends                    # 无数据库模块，路由前缀 /api/v1/amazon_trends
  fastapi-scaffold add --db orders --label 订单         # 生成数据库骨架，并注册仓储
  fastapi-scaffold add --db movies --singular movie      # 自动推断成 movy，手动指定
  fastapi-scaffold add amazon_trends --dry-run          # 只预览，不写文件

输出第一行会写出推断的单数，不对就加 --singular 重来。""",
    "remove": """示例（在项目根目录执行）：
  fastapi-scaffold remove orders --dry-run          # 先预览要删除和修改的内容
  fastapi-scaffold remove orders                    # 确认后删除，迁移保留
  fastapi-scaffold remove orders --purge-migration  # 旧版生成的建表迁移从未执行过时，连迁移一起删""",
    "skills": """示例（在项目根目录执行）：
  fastapi-scaffold skills                # 下载上游最新规范，覆盖 skills/ 下的本地副本
  fastapi-scaffold skills --check        # 只检查有没有更新，不写文件
  fastapi-scaffold skills --diff         # 显示与上游规范的差异，不写文件
  fastapi-scaffold skills --mirror       # GitHub 访问慢时使用加速源""",
    "agents": """示例（在项目根目录执行）：
  fastapi-scaffold agents                # 联网获取最新规范并预览差异
  fastapi-scaffold agents --check        # 检查是否有更新
  fastapi-scaffold agents --write        # 用仓库 main 上的规范替换 AGENTS.md
  fastapi-scaffold agents --offline      # 使用当前 CLI 内置的规范""",
    "update": """示例：
  fastapi-scaffold update                # 更新到最新版
  fastapi-scaffold update --check        # 只检查
  fastapi-scaffold update --mirror       # GitHub 访问慢时使用加速源
  fastapi-scaffold update --to 0.2.0     # 安装指定版本""",
}
# 必须带位置参数的命令：不带参数运行时显示该命令的帮助，而不是报错
_NEEDS_ARGUMENT = frozenset({"new", "add", "remove"})


class _Formatter(argparse.RawDescriptionHelpFormatter):
    """保留示例的换行，并把 usage: 换成中文。"""

    def add_usage(self, usage, actions, groups, prefix=None):
        # argparse 拼子命令的程序名时会传入空字符串前缀，只有 None 才替换
        super().add_usage(
            usage, actions, groups, "用法：" if prefix is None else prefix
        )


def _localize(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """把 argparse 自带的英文标题换成中文，并加上中文的 -h 说明。"""
    parser._positionals.title = "参数"
    parser._optionals.title = "选项"
    parser.add_argument("-h", "--help", action="help", help="显示帮助")
    return parser


def build_parser() -> tuple[
    argparse.ArgumentParser, dict[str, argparse.ArgumentParser]
]:
    parser = _localize(
        argparse.ArgumentParser(
            prog="fastapi-scaffold",
            description="生成 FastAPI 大型项目（分层架构 / PostgreSQL、MySQL 可选 / Redis 可选 / Docker 部署）",
            add_help=False,
            formatter_class=_Formatter,
        )
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="显示版本号",
    )
    sub = parser.add_subparsers(dest="command", metavar="<命令>", title="命令")

    def command(name: str, summary: str) -> argparse.ArgumentParser:
        return _localize(
            sub.add_parser(
                name,
                help=summary,
                description=summary,
                epilog=_EXAMPLES.get(name),
                formatter_class=_Formatter,
                add_help=False,
            )
        )

    new = command("new", "创建新项目")
    new.add_argument("target", type=Path, help="项目目录，如 ./order-service")
    new.add_argument("--name", help="项目名（小写+连字符），默认取目录名")
    new.add_argument("--title", help="展示名称，默认由项目名生成")
    new.add_argument("--port", type=int, default=18089, help="服务端口，默认 18089")
    new.add_argument("--force", action="store_true", help="目标目录非空时仍然写入")
    new.add_argument("--no-git", action="store_true", help="不初始化 git 仓库")
    new.add_argument(
        "--no-lock",
        action="store_true",
        help="跳过执行 uv lock，仍复制内置 uv.lock（如果存在）",
    )

    add = command("add", "新增业务模块骨架（加 --db 生成数据库层并接入工作单元）")
    add.add_argument(
        "--template",
        choices=("minimal", "http"),
        default="minimal",
        help="http 生成可运行的上游状态接口、依赖和测试",
    )
    add.add_argument("--diff", action="store_true", help="只预览生成内容和注册差异")
    add.add_argument(
        "name",
        help="模块名，用小写字母、数字和下划线，如 amazon_trends、orders。"
        "默认用作模块路由前缀，使用 --db 时也作为表名",
    )
    add.add_argument(
        "--route-prefix",
        metavar="路径",
        help="模块的静态路由前缀，如 /pinterest/trends，默认 /<模块名>。"
        "脚手架总路由会在其前面加上 /api/v1",
    )
    add.add_argument(
        "--db",
        action="store_true",
        help="生成实体、ORM 和仓储骨架，并把仓储接入 UnitOfWork",
    )
    add.add_argument(
        "--label",
        metavar="中文名",
        help="用于 OpenAPI 分组和文件说明，如 订单；默认使用英文单数名",
    )
    add.add_argument(
        "--singular",
        metavar="单数",
        help="手动指定单数，用于类名（Order）和实体文件名（order.py）。"
        "默认按英文规则推断（orders→order、categories→category），"
        "推断不出时，无数据库模块直接使用模块名，数据库模块需指定；也可覆盖推断结果",
    )
    add.add_argument(
        "--path",
        type=Path,
        default=Path.cwd(),
        metavar="目录",
        help="项目根目录（包含 src/ 和 alembic/ 的目录），默认当前目录",
    )
    add.add_argument(
        "--dry-run",
        action="store_true",
        help="只预览：列出将要生成和修改的文件，不写入任何内容。不确定时先加它看一遍",
    )
    add.add_argument(
        "--no-format",
        action="store_true",
        help="生成后不调用 ruff 整理 import 顺序和格式（默认会整理，需要先 uv sync）",
    )

    remove = command("remove", "删除 add 生成的业务模块，并撤销它在已有文件中的注册")
    remove.add_argument("name", help="模块名，与 add 时相同，如 orders")
    remove.add_argument(
        "--diff", action="store_true", help="只预览删除内容和撤销注册差异"
    )
    remove.add_argument(
        "--singular",
        metavar="单数",
        help="手动指定单数。默认从模块代码中读取，通常不需要",
    )
    remove.add_argument(
        "--path",
        type=Path,
        default=Path.cwd(),
        metavar="目录",
        help="项目根目录，默认当前目录",
    )
    remove.add_argument(
        "--purge-migration",
        action="store_true",
        help="连同建表迁移一起删除。仅适用于旧版生成的建表迁移，且从未在任何数据库执行过；"
        "默认保留迁移（已上线的表需另写删表迁移）",
    )
    remove.add_argument(
        "--dry-run",
        action="store_true",
        help="只预览：列出将要删除的文件和撤销的注册，不改动任何内容",
    )
    remove.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="不询问直接执行。默认会列出改动并要求输入 y 确认；脚本或 AI 等非交互环境必须加",
    )
    remove.add_argument(
        "--no-format",
        action="store_true",
        help="删除后不调用 ruff 整理被修改文件的格式",
    )

    for module_command in (add, remove):
        module_command.add_argument(
            "--file", metavar="相对路径", help="只预览该文件的 diff，隐含 --diff"
        )

    update = command("update", "把 fastapi-scaffold 更新到最新版本")
    update.add_argument(
        "--check", action="store_true", help="只检查是否有新版本，不下载"
    )
    update.add_argument(
        "--to", metavar="VERSION", help="安装指定版本，如 0.2.0（可降级）"
    )
    update.add_argument(
        "--mirror",
        nargs="?",
        const="1",
        metavar="URL",
        help="使用加速源下载（默认 gh-proxy.com，也可指定地址），失败时回退直连",
    )
    update.add_argument("--force", action="store_true", help="即使版本相同也重新安装")

    skills = command("skills", "更新项目 skills/ 下的上游规范（覆盖本地副本）")
    skills.add_argument(
        "--check", action="store_true", help="只检查，有更新时退出码为 1"
    )
    skills.add_argument(
        "--diff", action="store_true", help="显示差异，不写文件，有更新时退出码为 1"
    )
    skills.add_argument(
        "--path",
        type=Path,
        default=Path.cwd(),
        metavar="目录",
        help="项目根目录，默认当前目录",
    )
    skills.add_argument(
        "--mirror",
        nargs="?",
        const="1",
        metavar="URL",
        help="使用加速源下载（默认 gh-proxy.com，也可指定地址），失败时回退直连",
    )

    agents = command("agents", "联网预览或更新项目 AGENTS.md")
    agents.add_argument(
        "--path", type=Path, default=Path.cwd(), metavar="目录", help="项目根目录"
    )
    agents.add_argument(
        "--offline", action="store_true", help="使用当前 CLI 内置的规范"
    )
    agents_action = agents.add_mutually_exclusive_group()
    agents_action.add_argument(
        "--check", action="store_true", help="仅检查，有差异时退出码为 1"
    )
    agents_action.add_argument(
        "--write", action="store_true", help="应用更新，替换整个 AGENTS.md"
    )

    info = command("info", "显示版本与内置模板位置")
    return parser, {
        "new": new,
        "add": add,
        "remove": remove,
        "skills": skills,
        "agents": agents,
        "update": update,
        "info": info,
    }


def _run_new(args: argparse.Namespace) -> int:
    from fastapi_scaffold_cli.generator import GenerateError, ProjectOptions, generate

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
    print(f"✔ 项目 {name} 已创建：{target}")
    for note in notes:
        print(f"  - {note}")
    print(
        "\n下一步：\n"
        f"  cd {target}\n"
        "  uv sync\n"
        "  uv run python -m src.main\n"
        "  fastapi-scaffold add amazon_trends         # 新增无数据库模块\n"
        "  fastapi-scaffold add --db orders --label 订单   # 新增数据库模块\n"
        "\n数据库 / Redis 默认不使用；需要时在 config.toml 中开启，在 .env 中填写连接地址（见 README.md）\n"
        "LLM 默认关闭。需要时在 config.toml 设置 [llm] enabled = true 并配置模型，在 .env 填写模型密钥。\n"
        "开发规范见 AGENTS.md（AI 编码助手会自动读取）"
    )
    return 0


def _run_add(args: argparse.Namespace) -> int:
    from fastapi_scaffold_cli.module_generator import add_module, build_names

    names = build_names(args.name, args.singular, args.label, db=args.db)
    args.diff = args.diff or args.file is not None
    args.dry_run = args.dry_run or args.diff
    result = add_module(
        args.path.resolve(),
        names,
        db=args.db,
        route_prefix=args.route_prefix,
        template=args.template,
        diff=args.diff,
        diff_file=args.file,
        dry_run=args.dry_run,
        fmt=not args.no_format,
    )
    print(
        f"✔ 模块 {names.plural}（类名 {names.pascal}，单数 {names.singular}，"
        f"{'数据库骨架' if args.db else '无数据库骨架'}）"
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
    print(f"\n路由前缀（按默认总路由）：/api/v1{result.route_prefix}")
    if args.diff:
        print(result.diff, end="")
    if args.template == "http":
        print(
            f"GET /api/v1{result.route_prefix}/status；运行 uv run pytest tests/test_{names.plural}.py"
        )
        return 0
    if not args.dry_run:
        print("在模块路由文件中添加实际接口。")
        if args.db:
            print(
                f"用例可通过 uow.{names.plural} 调用仓储。按业务补充仓储实现和协议方法。"
            )
            print("定义并注册 ORM 模型后，再生成 Alembic 迁移。")
        else:
            print(
                "接入 HTTP 服务时，在 api/dependencies.py 的依赖函数中注入 HttpClientDep，"
                "用共享客户端构造适配器，以端口类型返回，再用 Depends 注入路由。"
            )
            print(f"装配示例见 infra/adapters/{names.plural}.py 的注释。")
    return 0


def _run_remove(args: argparse.Namespace) -> int:
    from fastapi_scaffold_cli.generator import GenerateError
    from fastapi_scaffold_cli.module_manifest import MANIFEST, changes_diff
    from fastapi_scaffold_cli.module_references import possible_references
    from fastapi_scaffold_cli.module_remover import (
        apply_removal,
        plan_removal,
        removal_import_warnings,
    )

    plan = plan_removal(
        args.path.resolve(),
        args.name,
        singular=args.singular,
        purge_migration=args.purge_migration,
    )
    names = plan.names
    print(f"模块 {names.plural}（类名 {names.pascal}，单数 {names.singular}）")
    print("\n  将删除文件：")
    for rel in plan.delete:
        flag = "  ← 未提交到 git，删除后无法找回" if rel in plan.uncommitted else ""
        print(f"    - {rel}{flag}")
    print("  将撤销注册：")
    for item in plan.unregistered:
        print(f"    ~ {item}")
    if plan.not_found:
        print("  没找到、将跳过（可能已手动修改过）：")
        for item in plan.not_found:
            print(f"    ? {item}")
    warnings = list(removal_import_warnings(plan))
    if warnings:
        print("  静态导入检查（已确认的引用及解析提示）：")
        for warning in warnings:
            print(f"    ! {warning}")
    edited = {rel: file.text for rel, file in plan.edits.items()}
    groups = {"源码": [], "配置": [], "其他文本": [], "Markdown 文档匹配": []}
    for category, ref in possible_references(
        plan.project, names.plural, plan.delete, edited
    ):
        groups[category].append(ref)
    for heading, refs in groups.items():
        if refs:
            print(f"  可能引用（{heading}）：")
        for ref in refs:
            print(f"    ? {ref}")
    if plan.manifest is not None:
        print(f"  更新模块清单 {MANIFEST}")
    if plan.shared_settings:
        print(f"  保留 {plan.shared_settings}（无差异）：HTTP 配置由项目共享。")
        print(
            f"  若已配置此模块，请核对 config.toml 的 [http.upstreams] 下的 {names.plural} "
            f"和 .env 中的 HTTP__UPSTREAMS__{names.plural.upper()}，确认无其他调用后可手工清理。"
        )
    args.diff = args.diff or args.file is not None
    if args.diff:
        changes = {**dict.fromkeys(plan.delete), **edited}
        if plan.manifest is not None:
            changes[MANIFEST] = plan.manifest or None
        selected = (
            Path(args.file.replace("\\", "/")).as_posix()
            if args.file is not None
            else None
        )
        if selected is None or selected != plan.shared_settings:
            print(changes_diff(plan.project, changes, args.file), end="")
    if plan.migration and not plan.purge_migration:
        print(f"  保留迁移：{plan.migration}（删除后需另写删表迁移，见执行后的提示）")

    if args.dry_run or args.diff:
        print("\n  dry-run：未写入任何文件")
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            raise GenerateError(
                "非交互环境请加 --yes 确认删除（建议先用 --dry-run 查看）"
            )
        answer = input("\n确认删除？[y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            print("已取消，未做任何改动")
            return 1

    notes = apply_removal(plan, fmt=not args.no_format)
    print(f"\n✔ 模块 {names.plural} 已删除")
    for note in notes:
        print(f"  - {note}")
    print("\n下一步：uv run ruff check . && uv run pytest")
    return 0


_SKILL_STATE = {"new": "新增", "changed": "有更新", "same": "已是最新"}


def _run_skills(args: argparse.Namespace) -> int:
    from fastapi_scaffold_cli.skills import SKILLS, sync_skills

    print("正在下载上游规范 ...")
    results = sync_skills(
        args.path, check_only=args.check, show_diff=args.diff, mirror=args.mirror
    )
    for item in results:
        label = _SKILL_STATE[item.state]
        suffix = "，已覆盖" if item.written else ""
        print(f"  {label}{suffix}  {item.path}  ← {SKILLS[item.name][0]}")
        if item.diff:
            print(item.diff)
    if args.check or args.diff:
        pending = any(item.state != "same" for item in results)
        print(
            "有更新，执行 fastapi-scaffold skills 覆盖本地副本"
            if pending
            else "本地副本已是最新"
        )
        return int(pending)
    if not any(item.written for item in results):
        print("本地副本已是最新")
    return 0


def _run_update(args: argparse.Namespace) -> int:
    from fastapi_scaffold_cli.updater import self_update

    exe = Path(sys.executable) if getattr(sys, "frozen", False) else None
    if not args.check:
        print("正在检查新版本 ...")
    result = self_update(
        exe=exe,
        to=args.to,
        mirror=args.mirror,
        check_only=args.check,
        force=args.force,
    )
    print(("✔ " if result.updated else "") + result.message)
    return 0


def _run_agents(args: argparse.Namespace) -> int:
    from difflib import unified_diff
    from http.client import HTTPException
    from shutil import copymode
    from tempfile import TemporaryDirectory
    from time import time_ns

    from fastapi_scaffold_cli.generator import (
        GenerateError,
        find_template_dir,
        render_agents,
    )
    from fastapi_scaffold_cli.module_generator import detect_package
    from fastapi_scaffold_cli.updater import REPO, http_get

    project = args.path.resolve()
    detect_package(project)
    path = project / "AGENTS.md"
    source = "CLI 内置规范" if args.offline else "GitHub main"
    try:
        exists = path.exists()
        current = path.read_text(encoding="utf-8") if exists else ""
        if args.offline:
            template = (find_template_dir() / path.name).read_text(encoding="utf-8")
        else:
            # 使用独立 URL 避免复用 CDN 缓存下的旧文档。
            url = f"https://raw.githubusercontent.com/{REPO}/refs/heads/main/AGENTS.md?sync={time_ns()}"
            try:
                template = http_get(url, 15).decode("utf-8-sig")
            except (OSError, HTTPException, UnicodeError) as exc:
                raise GenerateError(
                    f"无法拉取 {source} 的 AGENTS.md：{exc}。如需使用内置规范，可加 --offline"
                ) from exc
            if not template.startswith("# AGENTS.md"):
                raise GenerateError(f"{source} 返回的内容缺少 AGENTS.md 标题")
        updated = render_agents(project, template.replace("\r\n", "\n"))
        if exists and current == updated:
            print(f"AGENTS.md 与 {source} 一致")
        elif args.check:
            print(f"AGENTS.md 与 {source} 有差异")
            return 1
        elif args.write:
            with TemporaryDirectory(dir=project) as staging:
                candidate = Path(staging) / path.name
                candidate.write_text(updated, encoding="utf-8", newline="")
                if exists:
                    copymode(path, candidate)
                candidate.replace(path)
            print(f"已用 {source} 更新 {path}")
        else:
            for line in unified_diff(
                current.splitlines(),
                updated.splitlines(),
                fromfile="AGENTS.md（当前项目）",
                tofile=f"AGENTS.md（{source}）",
                lineterm="",
            ):
                print(line)
            offline = " --offline" if args.offline else ""
            print(f"\n确认差异后可用 fastapi-scaffold agents --write{offline} 应用更新")
    except (OSError, UnicodeError) as exc:
        raise GenerateError(f"无法读取或更新 {path}：{exc}") from exc
    return 0


def main(argv: list[str] | None = None) -> int:
    # Windows 旧控制台默认 GBK，统一输出 UTF-8 避免中文乱码/报错
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if os.name == "nt" and getattr(sys, "frozen", False):
        from fastapi_scaffold_cli.updater import cleanup_old_executable

        cleanup_old_executable()

    argv = sys.argv[1:] if argv is None else argv
    parser, commands = build_parser()
    if len(argv) == 1 and argv[0] in _NEEDS_ARGUMENT:
        commands[argv[0]].print_help()
        return 0
    args = parser.parse_args(argv)
    if args.command is None:
        print(OVERVIEW, end="")
        return 0

    # 版本与帮助无需加载模板生成器和联网相关模块。
    from fastapi_scaffold_cli.generator import GenerateError, find_template_dir

    handlers = {
        "new": _run_new,
        "add": _run_add,
        "remove": _run_remove,
        "skills": _run_skills,
        "agents": _run_agents,
        "update": _run_update,
    }
    try:
        if args.command == "info":
            print(f"fastapi-scaffold {__version__}\n模板目录：{find_template_dir()}")
            return 0
        return handlers[args.command](args)
    except GenerateError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已取消", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
