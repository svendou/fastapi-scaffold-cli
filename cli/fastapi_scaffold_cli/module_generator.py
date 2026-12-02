"""生成业务模块骨架，注册路由及数据库模块的仓储。"""

import ast
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from textwrap import dedent

from fastapi_scaffold_cli.generator import (
    GenerateError,
    run_command,
)
from fastapi_scaffold_cli.module_examples import (
    DB_EXAMPLES,
    NO_DB_EXAMPLES,
    render_example,
)
from fastapi_scaffold_cli.module_http import (
    HTTP_FILES,
    dependency_block,
    upstream_hint,
)
from fastapi_scaffold_cli.module_manifest import MANIFEST, add_entry, changes_diff

MODULE_PATTERN = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")
RESERVED_NAMES = frozenset(
    {"health", "common"}
)  # 与骨架里已有的 health 路由、common DTO 冲突

ANCHOR_ROUTERS = "[scaffold:routers]"
ANCHOR_UOW_ATTRS = "[scaffold:uow-attributes]"
ANCHOR_REPOSITORIES = "[scaffold:repositories]"
SUPPORTED_PACKAGES = ("src", "app")
REPOSITORY_PORTS = "{pkg}/application/ports/repositories"
REPOSITORY_PORT_FILE = REPOSITORY_PORTS + "/{p}.py"
SQL_REPOSITORY_FILE = "{pkg}/infra/repositories/{p}.py"

# 共用的文件路径与职责说明。旧模块也用这些路径，remove 继续支持清理旧注册。
COMMON_FILES = {
    "{pkg}/api/routers/{p}.py": "定义模块的路由、接口参数和注入依赖。",
    "{pkg}/application/dto/{p}.py": "定义模块的请求、响应和数据校验模型。",
    "{pkg}/application/use_cases/{p}.py": "编排应用用例和业务规则，通过端口访问外部能力。",
    "tests/test_{p}.py": "覆盖模块的接口契约、业务行为和错误场景。",
}
DB_FILES = {
    REPOSITORY_PORT_FILE: "声明用例可调用的仓储方法，具体实现位于 infra。",
    "{pkg}/domain/entities/{s}.py": "定义领域实体和实体自身的业务约束。",
    "{pkg}/infra/db/models/{s}.py": "定义 SQLAlchemy 模型和表结构，并在模型注册表登记。",
    SQL_REPOSITORY_FILE: "实现仓储端口，处理数据库读写和 ORM 与领域实体转换。",
}
NO_DB_FILES = {
    "{pkg}/application/ports/{p}.py": "定义应用层依赖的外部能力协议。",
    "{pkg}/infra/adapters/{p}.py": "实现外部服务端口，处理请求、响应转换和上游异常。",
}
_REQUIRED_PROJECT_FILES = (
    "{pkg}/main.py",
    "{pkg}/api/router.py",
    "{pkg}/api/dependencies.py",
    "{pkg}/infra/db/unit_of_work.py",
    "{pkg}/infra/db/models/__init__.py",
)


def detect_package(project: Path) -> str:
    """识别项目的顶层包名：src（当前模板）或 app（0.2.4、0.2.5 生成的项目）。"""
    for package in SUPPORTED_PACKAGES:
        if (project / package / "main.py").is_file() and (
            project / package / "api" / "router.py"
        ).is_file():
            return package
    raise GenerateError(
        f"{project} 不是 fastapi-scaffold 生成的项目（找不到 src/main.py），请在项目根目录执行"
    )


def check_project(project: Path) -> str:
    """校验项目结构完整，返回包名。"""
    package = detect_package(project)
    required = [p.format(pkg=package) for p in _REQUIRED_PROJECT_FILES]
    required.append(repository_ports_path(project, package))
    missing = [p for p in required if not (project / p).is_file()]
    if missing or not (project / "alembic" / "versions").is_dir():
        raise GenerateError(
            f"{project} 不是 fastapi-scaffold 生成的项目（缺少 {(missing or ['alembic/versions'])[0]}）"
        )
    return package


def repository_ports_path(project: Path, pkg: str) -> str:
    """定位工作单元协议，兼容旧项目的包入口与单文件结构。"""
    base = REPOSITORY_PORTS.format(pkg=pkg)
    entry = f"{base}/__init__.py"
    legacy = f"{base}.py"
    if (project / entry).is_file():
        if (project / legacy).exists():
            raise GenerateError(
                f"仓储端口路径冲突：{entry} 与 {legacy} 同时存在，请先核对这两个文件"
            )
        uow = f"{base}/_unit_of_work.py"
        return uow if (project / uow).is_file() else entry
    return legacy


# ------------------------------------------------------------------ 命名 ---


def _pascal(snake: str) -> str:
    return "".join(part.capitalize() for part in snake.split("_"))


@dataclass(frozen=True, slots=True)
class ModuleNames:
    plural: str  # orders      → 路由前缀 / 表名 / 文件名
    singular: str  # order     → 实体文件名 / 变量名
    label: str  # 订单         → 文案与 docstring

    @property
    def pascal(self) -> str:
        return _pascal(self.singular)


def infer_singular(plural: str) -> str | None:
    """按英文规则推断单数；推断不了返回 None，由调用方要求 --singular。"""
    head, sep, last = plural.rpartition("_")
    for suffix, replacement in (
        ("ies", "y"),
        ("sses", "ss"),
        ("shes", "sh"),
        ("ches", "ch"),
        ("xes", "x"),
        ("zes", "z"),
        ("uses", "us"),
    ):
        if last.endswith(suffix) and len(last) > len(suffix):
            return f"{head}{sep}{last[: -len(suffix)]}{replacement}"
    if last.endswith("s") and not last.endswith(("ss", "us", "is")) and len(last) > 1:
        return f"{head}{sep}{last[:-1]}"
    return None


def build_names(
    plural: str, singular: str | None, label: str | None, *, db: bool = True
) -> ModuleNames:
    if not MODULE_PATTERN.match(plural):
        raise GenerateError(
            "模块名只能用小写字母、数字、下划线，且以字母开头，如 orders、line_items"
        )
    if plural in RESERVED_NAMES:
        raise GenerateError(f"模块名 {plural} 与内置模块冲突，请换一个")
    singular = singular or infer_singular(plural)
    if singular is None and not db:
        singular = plural
    if singular is None:
        raise GenerateError(
            f"无法推断 {plural} 的单数形式，请用 --singular 指定，"
            f"如 fastapi-scaffold add --db {plural} --singular {plural}_item"
        )
    if not MODULE_PATTERN.match(singular):
        raise GenerateError("--singular 只能用小写字母、数字、下划线，且以字母开头")
    if singular in RESERVED_NAMES:
        raise GenerateError(f"单数名 {singular} 与内置模块冲突，请换一个")
    return ModuleNames(plural=plural, singular=singular, label=label or singular)


# ------------------------------------------------------------- 文本编辑 ---

_FROM_RE = re.compile(r"^from\s+(\S+)\s+import\b")


@dataclass(slots=True)
class _Import:
    start: int
    end: int  # 含
    module: str
    is_from: bool


def _scan_imports(lines: list[str]) -> list[_Import]:
    found: list[_Import] = []
    in_docstring = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if in_docstring:
            in_docstring = '"""' not in line
            i += 1
            continue
        if line.startswith('"""'):
            in_docstring = line.count('"""') == 1
            i += 1
            continue
        match = _FROM_RE.match(line)
        if match or line.startswith("import "):
            end = i
            if "(" in line and ")" not in line:
                while ")" not in lines[end]:
                    end += 1
            module = match.group(1) if match else line.split()[1].rstrip(",")
            found.append(_Import(i, end, module, is_from=bool(match)))
            i = end + 1
            continue
        i += 1
    return found


def insert_import(text: str, statement: str) -> str:
    """按模块名字母序把 `from src.x import Y` 插入同一顶层包的 import 区；已存在则原样返回。"""
    if statement in text:
        return text
    match = _FROM_RE.match(statement)
    if match is None:
        raise GenerateError(f"不支持的 import 语句：{statement}")
    module = match.group(1).lower()

    lines = text.split("\n")
    imports = _scan_imports(lines)
    top = module.split(".")[0]
    first_party = [i for i in imports if i.is_from and i.module.split(".")[0] == top]
    if first_party:
        for existing in first_party:
            if existing.module.lower() > module:
                lines.insert(existing.start, statement)
                break
        else:
            lines.insert(first_party[-1].end + 1, statement)
    elif imports:
        lines[imports[-1].end + 1 : imports[-1].end + 1] = ["", statement]
    else:
        # 文件里还没有任何 import（如只有文档字符串的 models/__init__.py）：放在文档字符串之后
        end = _docstring_end(lines)
        if end is None:
            lines[0:0] = [statement, ""]
        else:
            lines[end + 1 : end + 1] = ["", statement]
    return "\n".join(lines)


def _docstring_end(lines: list[str]) -> int | None:
    """模块文档字符串结束行的下标；没有文档字符串返回 None。"""
    if not lines or not lines[0].startswith('"""'):
        return None
    if lines[0].count('"""') >= 2:
        return 0
    for i in range(1, len(lines)):
        if '"""' in lines[i]:
            return i
    return None


def add_name_to_import(text: str, module: str, name: str) -> str:
    """`from m import a, b` → `from m import a, b, name`（字母序，过长自动换行）。"""
    lines = text.split("\n")
    for imp in _scan_imports(lines):
        if imp.is_from and imp.module == module:
            block = "\n".join(lines[imp.start : imp.end + 1])
            body = block.split(" import ", 1)[1].replace("(", " ").replace(")", " ")
            names = [n.strip() for n in body.replace("\n", " ").split(",") if n.strip()]
            if name in names:
                return text
            names = sorted({*names, name}, key=str.lower)
            single = f"from {module} import {', '.join(names)}"
            lines[imp.start : imp.end + 1] = (
                [single]
                if len(single) <= 88
                else [f"from {module} import (", *[f"    {n}," for n in names], ")"]
            )
            return "\n".join(lines)
    # 还没有任何业务路由（新项目的 router.py 里没有 `from ...routers import`）：新增一条
    return insert_import(text, f"from {module} import {name}")


def insert_before_anchor(
    text: str, anchor: str, new_lines: list[str], file: str
) -> str:
    lines = text.split("\n")
    hits = [i for i, line in enumerate(lines) if anchor in line]
    if len(hits) != 1:
        raise GenerateError(
            f"{file} 中没有找到唯一的注册锚点 `{anchor}`（注释被删除或重复）。"
            "请恢复该注释行，或按 AGENTS.md 第 4 节手动注册"
        )
    lines[hits[0] : hits[0]] = new_lines
    return "\n".join(lines)


# ------------------------------------------------------------------ 迁移 ---


def find_alembic_head(versions_dir: Path) -> str | None:
    """当前迁移 head；还没有任何迁移（新项目）时返回 None。"""
    revisions: set[str] = set()
    parents: set[str] = set()
    for file in versions_dir.glob("*.py"):
        source = file.read_text(encoding="utf-8")
        rev = re.search(
            r'^revision\s*(?::[^=\n]+)?=\s*["\']([^"\']+)["\']', source, re.M
        )
        down = re.search(
            r'^down_revision\s*(?::[^=\n]+)?=\s*(?:None|["\']([^"\']+)["\'])',
            source,
            re.M,
        )
        if rev:
            revisions.add(rev.group(1))
        if down and down.group(1):
            parents.add(down.group(1))
    if not revisions:
        return None
    heads = revisions - parents
    if len(heads) != 1:
        raise GenerateError(
            f"无法确定迁移 head（找到 {sorted(heads) or '0 个'}）。请先合并分支迁移或初始化迁移后再试"
        )
    return next(iter(heads))


# ------------------------------------------------------------------ 主流程 ---


@dataclass(slots=True)
class ModuleResult:
    route_prefix: str
    diff: str = ""
    created: list[str] = field(default_factory=list)
    modified: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class _TextFile:
    text: str  # 统一为 \n
    eol: str


def _read(path: Path) -> _TextFile:
    # read_text(newline=) 需要 Python 3.13，这里读字节以兼容 3.11，并保留原换行符
    raw = path.read_bytes().decode("utf-8")
    return _TextFile(raw.replace("\r\n", "\n"), "\r\n" if "\r\n" in raw else "\n")


def _write(path: Path, file: _TextFile) -> None:
    text = file.text if file.eol == "\n" else file.text.replace("\n", file.eol)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def _format_files(project: Path, files: list[str]) -> bool:
    """尽力用项目自带的 ruff 整理 import 顺序与格式；环境没准备好时静默跳过。"""
    uv = shutil.which("uv")
    if uv is None:
        return False
    run_command(
        [
            uv,
            "run",
            "--no-sync",
            "ruff",
            "check",
            "--select",
            "I",
            "--fix",
            "--quiet",
            *files,
        ],
        project,
    )
    return run_command(
        [uv, "run", "--no-sync", "ruff", "format", "--quiet", *files], project
    )


def _move_ports_to_package(file: _TextFile, path: str) -> None:
    """移入同名包时修正相对导入，保留已有协议和注释。"""
    try:
        tree = ast.parse(file.text, filename=path)
    except SyntaxError as exc:
        raise GenerateError(f"无法迁移 {path}：{exc}") from exc
    lines = file.text.split("\n")
    imports = sorted(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.level
        ),
        key=lambda node: (node.lineno, node.col_offset),
        reverse=True,
    )
    for node in imports:
        index = node.lineno - 1
        start = node.col_offset
        raw = lines[index].encode()
        match = re.match(rb"from[ \t]+(?=\.)", raw[start:])
        if match is None:
            raise GenerateError(f"请先将 {path}:{node.lineno} 的相对导入整理为常规写法")
        at = start + match.end()
        lines[index] = (raw[:at] + b"." + raw[at:]).decode()
    file.text = "\n".join(lines)


def _register_repository(
    project: Path, pkg: str, names: ModuleNames
) -> tuple[dict[str, _TextFile], str | None]:
    ports_path = repository_ports_path(project, pkg)
    uow_path = f"{pkg}/infra/db/unit_of_work.py"
    for rel in (ports_path, uow_path, f"{pkg}/infra/repositories/base.py"):
        if not (project / rel).is_file():
            raise GenerateError(f"项目缺少 {rel}，无法注册仓储")
    ports, uow = _read(project / ports_path), _read(project / uow_path)
    name = names.plural
    protocol = f"{names.pascal}Repository"
    implementation = f"Sql{protocol}"
    if re.search(
        rf"^class {protocol}\b|^    {name}\s*:", ports.text, re.M
    ) or re.search(rf"^\s+self\.{name}\s*=", uow.text, re.M):
        raise GenerateError(
            f"仓储 {name} 已注册，请检查工作单元或指定不同的 --singular"
        )

    legacy = f"{REPOSITORY_PORTS.format(pkg=pkg)}.py"
    old_ports_path = legacy if ports_path == legacy else None
    if old_ports_path:
        package_dir = project / old_ports_path.removesuffix(".py")
        if package_dir.exists() and not package_dir.is_dir():
            raise GenerateError(f"仓储端口目录冲突：{package_dir.relative_to(project)}")
        _move_ports_to_package(ports, ports_path)
        ports_path = f"{old_ports_path.removesuffix('.py')}/__init__.py"
        if (project / ports_path).exists():
            raise GenerateError(f"不能覆盖 {ports_path}")

    ports.text = insert_import(
        ports.text,
        f"from {pkg}.application.ports.repositories.{name} import {protocol}",
    )
    ports.text = insert_before_anchor(
        ports.text, ANCHOR_UOW_ATTRS, [f"    {name}: {protocol}"], ports_path
    )
    uow.text = insert_import(
        uow.text, f"from {pkg}.infra.repositories.{name} import {implementation}"
    )
    uow.text = insert_before_anchor(
        uow.text,
        ANCHOR_REPOSITORIES,
        [f"        self.{name} = {implementation}(session)"],
        uow_path,
    )
    return {uow_path: uow, ports_path: ports}, old_ports_path


def add_module(
    project: Path,
    names: ModuleNames,
    *,
    db: bool = True,
    route_prefix: str | None = None,
    template: str = "minimal",
    diff: bool = False,
    diff_file: str | None = None,
    dry_run: bool = False,
    fmt: bool = True,
) -> ModuleResult:
    pkg = detect_package(project)
    p, s = names.plural, names.singular
    if template not in {"minimal", "http"} or (template == "http" and db):
        raise GenerateError("--template http 适用于无数据库模块")
    diff = diff or diff_file is not None
    dry_run = dry_run or diff
    prefix = f"/{p}" if route_prefix is None else route_prefix
    if not re.fullmatch(r"(?:/[\w.~\-]+)+", prefix) or any(
        segment in {".", ".."} for segment in prefix.split("/")
    ):
        raise GenerateError(
            "--route-prefix 需要以 / 开头的静态路径，如 /pinterest/trends。"
            "路径段可含字母、数字、下划线、连字符、点和波浪号，"
            "不能包含空段、独立的 . 或 ..，或以 / 结尾。"
        )
    files = COMMON_FILES | (DB_FILES if db else NO_DB_FILES)
    examples = DB_EXAMPLES if db else NO_DB_EXAMPLES
    classes = {}
    if db:
        classes = {
            REPOSITORY_PORT_FILE: (
                "\nfrom typing import Protocol\n\n\n"
                f"class {names.pascal}Repository(Protocol):\n"
                '    """模块仓储协议。"""\n'
            ),
            SQL_REPOSITORY_FILE: (
                f"\nfrom {pkg}.infra.repositories.base import SqlRepository\n\n\n"
                f"class Sql{names.pascal}Repository(SqlRepository):\n"
                '    """按业务实现仓储方法，使用工作单元提供的会话。"""\n'
            ),
        }
    created = {}
    for pattern, role in files.items():
        path = pattern.format(pkg=pkg, p=p, s=s)
        docstring = json.dumps(f"{names.label}模块。{role}", ensure_ascii=False)
        created[path] = f"{docstring}\n{classes.get(pattern, '')}"
        if template == "http":
            created[path] += (
                "\n"
                + dedent(HTTP_FILES[pattern])
                .strip()
                .format(
                    pkg=pkg,
                    p=p,
                    env_module=p.upper(),
                    s=s,
                    name=names.pascal,
                    prefix=json.dumps(prefix, ensure_ascii=False),
                    route=prefix,
                    tag=json.dumps(names.label, ensure_ascii=False),
                )
                + "\n"
            )
        elif pattern in examples:
            created[path] += render_example(
                examples[pattern],
                pkg,
                p,
                s,
                names.pascal,
                route_prefix=prefix,
                indent="    " if pattern in classes else "",
            )

    module_router = f"{pkg}/api/routers/{p}.py"
    module_kind = "db-ports" if db else "no-db"
    tag = json.dumps(names.label, ensure_ascii=False)
    if template != "http":
        created[module_router] += (
            "\nfrom fastapi import APIRouter\n\n"
            f"# [scaffold:module:{module_kind}:{s}]\n"
            f'router = APIRouter(prefix="{prefix}", tags=[{tag}])\n'
        )
    conflicts = [
        rel
        for rel in created
        if (project / rel).exists() or (project / rel).with_suffix("").is_dir()
    ]
    if conflicts:
        raise GenerateError(f"模块 {p} 已存在，文件冲突：{', '.join(conflicts)}")

    route_rel = f"{pkg}/api/router.py"
    router = _read(project / route_rel)
    registration = f"api_router.include_router({p}.router)"
    if registration in router.text.splitlines():
        raise GenerateError(f"模块 {p} 已存在，路由已经注册")
    router.text = add_name_to_import(router.text, f"{pkg}.api.routers", p)
    router.text = insert_before_anchor(
        router.text, ANCHOR_ROUTERS, [registration], route_rel
    )

    edits = {route_rel: router}
    if template == "http":
        dep_rel = f"{pkg}/api/dependencies.py"
        settings_rel = f"{pkg}/config/settings.py"
        settings = _read(project / settings_rel)
        http_settings = next(
            (
                node
                for node in ast.parse(settings.text).body
                if isinstance(node, ast.ClassDef) and node.name == "HTTPSettings"
            ),
            None,
        )
        if http_settings is None:
            raise GenerateError(
                f"{settings_rel} 缺少 HTTPSettings，无法注册模块上游配置"
            )
        if not any(
            isinstance(field, ast.AnnAssign)
            and isinstance(field.target, ast.Name)
            and field.target.id == "upstreams"
            for field in http_settings.body
        ):
            # Older projects gain the same shared field as newly generated projects.
            lines = settings.text.splitlines(keepends=True)
            lines.insert(
                http_settings.end_lineno,
                "    upstreams: dict[str, HttpUrl] = Field(default_factory=dict)\n",
            )
            settings.text = insert_import(
                "".join(lines), "from pydantic.networks import HttpUrl"
            )
            edits[settings_rel] = settings
        deps = _read(project / dep_rel)
        if re.search(
            rf"\b(?:{names.pascal}StatusDep|Http{names.pascal}Reader|{names.pascal}Reader|get_{p}_reader)\b",
            deps.text,
        ):
            raise GenerateError(f"{dep_rel} 已存在同名模块依赖")
        for layer, symbol in (
            ("application.ports", f"{names.pascal}Reader"),
            ("infra.adapters", f"Http{names.pascal}Reader"),
        ):
            deps.text = insert_import(
                deps.text, f"from {pkg}.{layer}.{p} import {symbol}"
            )
        deps.text = insert_before_anchor(
            deps.text,
            "[scaffold:service-dependencies]",
            [dependency_block(p, names.pascal), "", ""],
            dep_rel,
        )
        edits[dep_rel] = deps
    old_ports_path = None
    if db:
        repository_edits, old_ports_path = _register_repository(project, pkg, names)
        edits.update(repository_edits)
    result = ModuleResult(
        route_prefix=prefix, created=sorted(created), modified=sorted(edits)
    )
    manifest = add_entry(
        project, p, "db" if db else template, s, prefix, sorted(created)
    )
    result.notes.append(f"更新模块清单 {MANIFEST}")
    if template == "http":
        if settings_rel in edits:
            result.notes.append(
                f"{settings_rel} 首次补充项目共享的 HTTPSettings.upstreams 配置，供各模块复用，删除模块时保留。"
            )
        result.notes.append(
            f"{pkg}/api/dependencies.py 注册 get_{p}_reader 和 {names.pascal}StatusDep"
        )
        if not dry_run:
            result.notes.append(upstream_hint(p))
    if diff:
        changes = {
            **created,
            **{rel: file.text for rel, file in edits.items()},
            MANIFEST: manifest,
        }
        if old_ports_path:
            changes[old_ports_path] = None
        selected = (
            Path(diff_file.replace("\\", "/")).as_posix()
            if diff_file is not None
            else None
        )
        if (
            template == "http"
            and selected == settings_rel
            and settings_rel not in edits
        ):
            result.notes.append(
                f"{settings_rel} 的共享配置 HTTPSettings.upstreams 已存在，无差异。"
            )
        else:
            result.diff = changes_diff(project, changes, diff_file)
    if old_ports_path:
        new_ports_path = f"{old_ports_path.removesuffix('.py')}/__init__.py"
        result.notes.append(
            f"{old_ports_path} 迁至 {new_ports_path}，原导入路径继续可用"
        )
    if dry_run:
        result.notes.append("dry-run：未写入任何文件")
        return result

    for rel_path, content in created.items():
        _write(project / rel_path, _TextFile(content, "\n"))
    for rel_path, file in edits.items():
        _write(project / rel_path, file)
    if old_ports_path:
        (project / old_ports_path).unlink()
    _write(project / MANIFEST, _TextFile(manifest, "\n"))

    if fmt and not _format_files(project, [*result.created, *result.modified]):
        result.notes.append(
            "未能运行 ruff（请先 uv sync），可稍后执行 uv run ruff format ."
        )
    return result
