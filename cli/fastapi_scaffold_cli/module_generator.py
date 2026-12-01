"""add：渲染无数据库模块或 CRUD 模块，并注册到现有文件。

新项目的骨架里没有任何业务模块（没有登录、用户、示例数据），业务模块都由本命令按需生成；
生成的是公开接口，登录与权限由使用者按业务自行加入。

设计要点
    1. 模块文件由样板做名称替换生成，样板改了生成结果自动同步，不维护第二份模板
    2. 注册点使用 `# [scaffold:xxx]` 锚点注释定位；import 按字母序插入，不依赖行号
    3. 先在内存里算出全部新文件与修改，校验全部通过后才一次性写盘，失败不留半成品
    4. 迁移文件按当前 alembic head 生成，与 ORM 模型一致性由 `alembic check` 保证
"""

import re
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from fastapi_scaffold_cli.generator import (
    GenerateError,
    find_template_dir,
    run_command,
)

MODULE_PATTERN = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")
RESERVED_NAMES = frozenset(
    {"health", "common"}
)  # 与骨架里已有的 health 路由、common DTO 冲突

ANCHOR_PROTOCOLS = "[scaffold:repository-protocols]"
ANCHOR_UOW_ATTRS = "[scaffold:uow-attributes]"
ANCHOR_REPOSITORIES = "[scaffold:repositories]"
ANCHOR_SERVICES = "[scaffold:service-dependencies]"
ANCHOR_ROUTERS = "[scaffold:routers]"

# 内置模板的顶层包名。0.2.4、0.2.5 生成的项目用的是 app，add / remove 两种都支持
TEMPLATE_PACKAGE = "src"
SUPPORTED_PACKAGES = ("src", "app")

# 样板目录（相对内置模板根目录）；其中 protocol.py 是仓储协议样板
SAMPLES_ROOT = "scaffold_samples/crud"

# 样板文件（样板目录内路径）→ 新模块文件（{pkg} 项目包名，{s} 单数，{p} 复数）
_SAMPLES = (
    ("src/domain/entities/item.py", "{pkg}/domain/entities/{s}.py"),
    ("src/application/dto/items.py", "{pkg}/application/dto/{p}.py"),
    ("src/application/use_cases/items.py", "{pkg}/application/use_cases/{p}.py"),
    ("src/infra/db/models/item.py", "{pkg}/infra/db/models/{s}.py"),
    ("src/infra/repositories/items.py", "{pkg}/infra/repositories/{p}.py"),
    ("src/api/routers/items.py", "{pkg}/api/routers/{p}.py"),
    ("tests/test_items.py", "tests/test_{p}.py"),
)
NO_DB_SAMPLES = (
    ("src/application/dto/items.py", "{pkg}/application/dto/{p}.py"),
    ("src/application/ports/items.py", "{pkg}/application/ports/{p}.py"),
    ("src/application/use_cases/items.py", "{pkg}/application/use_cases/{p}.py"),
    ("src/infra/adapters/items.py", "{pkg}/infra/adapters/{p}.py"),
    ("src/api/routers/items.py", "{pkg}/api/routers/{p}.py"),
    ("tests/test_items.py", "tests/test_{p}.py"),
)
_REQUIRED_PROJECT_FILES = (
    "{pkg}/main.py",
    "{pkg}/api/router.py",
    "{pkg}/api/dependencies.py",
    "{pkg}/application/ports/repositories.py",
    "{pkg}/infra/db/unit_of_work.py",
    "{pkg}/infra/db/models/__init__.py",
)
_SAMPLE_PROTOCOL_HEADER = "class ItemRepository(Protocol):"
_TOKEN = re.compile(r"items|Items|item|Item")
_LABEL_PLACEHOLDER = "#LABEL#"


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
    missing = [p for p in required if not (project / p).is_file()]
    if missing or not (project / "alembic" / "versions").is_dir():
        raise GenerateError(
            f"{project} 不是 fastapi-scaffold 生成的项目（缺少 {(missing or ['alembic/versions'])[0]}）"
        )
    return package


def retarget_imports(text: str, package: str) -> str:
    """把样板里的 `src.` 导入改成项目实际的包名（0.2.4、0.2.5 生成的项目为 app）。"""
    if package == TEMPLATE_PACKAGE:
        return text
    return re.sub(
        rf"^(\s*)(from|import) {TEMPLATE_PACKAGE}\.",
        rf"\1\2 {package}.",
        text,
        flags=re.M,
    )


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

    @property
    def pascal_plural(self) -> str:
        return _pascal(self.plural)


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


# ------------------------------------------------------------------ 渲染 ---


def _label_replacements(label: str) -> tuple[tuple[str, str], ...]:
    return (
        ("示例业务实体：物品。新业务实体参照此文件编写。", f"{label}实体。"),
        ("示例业务表：物品。", f"{label}表。"),
        ("示例业务接口：物品 CRUD。新增业务模块时复制本文件。", f"{label}接口：CRUD。"),
        ("示例业务 DTO：物品。", f"{label} DTO。"),
        (
            "示例业务用例：物品 CRUD。新业务模块参照此文件编写。",
            f"{label}用例：CRUD。",
        ),
        ("示例业务仓储：物品。", f"{label}仓储。"),
        ("示例：物品", label),
    )


def render_sample(text: str, names: ModuleNames) -> str:
    """把 items 样板里的名称替换为新模块名。

    用单遍正则替换：模块名本身含 item 时（如 line_items）不会被二次替换。
    中文名先用占位符占位，名称替换完成后再写入，避免默认中文名（取自英文单数）被再次替换。
    """
    for old, new in _label_replacements(_LABEL_PLACEHOLDER):
        text = text.replace(old, new)
    text = text.replace("物品", _LABEL_PLACEHOLDER)

    mapping = {
        "items": names.plural,
        "Items": names.pascal_plural,
        "item": names.singular,
        "Item": names.pascal,
    }

    def replace(match: re.Match[str]) -> str:
        word = match.group(0)
        start, end = match.span()
        # Page(items=...) 与 data["items"] 是通用分页 DTO 的字段名，不是业务名
        is_page_keyword = text[end : end + 1] == "=" and text[end : end + 2] != "=="
        is_page_key = text[max(start - 2, 0) : start] == '["'
        if word == "items" and (is_page_keyword or is_page_key):
            return word
        return mapping[word]

    return _TOKEN.sub(replace, text).replace(_LABEL_PLACEHOLDER, names.label)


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


def render_migration(
    names: ModuleNames, revision: str, down_revision: str | None
) -> str:
    t = names.plural
    down = f'"{down_revision}"' if down_revision else "None"
    return f'''"""add {t}

Revision ID: {revision}
Revises: {down_revision or ""}
Create Date: {date.today().isoformat()}
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "{revision}"
down_revision: str | None = {down}
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "{t}",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_{t}")),
    )


def downgrade() -> None:
    op.drop_table("{t}")
'''


# ------------------------------------------------------------------ 主流程 ---


@dataclass(slots=True)
class ModuleResult:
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


def add_module(
    project: Path,
    names: ModuleNames,
    *,
    db: bool = True,
    dry_run: bool = False,
    fmt: bool = True,
) -> ModuleResult:
    pkg = check_project(project) if db else detect_package(project)
    versions_dir = project / "alembic" / "versions"

    template = find_template_dir() / (SAMPLES_ROOT if db else "scaffold_samples/no_db")
    p, s = names.plural, names.singular

    # 1) 新文件：从样板渲染
    created: dict[str, str] = {}
    for sample_rel, target_pattern in _SAMPLES if db else NO_DB_SAMPLES:
        sample = template / sample_rel
        if not sample.is_file():
            raise GenerateError(
                f"内置模板缺少样板文件 {sample_rel}，请升级 fastapi-scaffold"
            )
        created[target_pattern.format(pkg=pkg, s=s, p=p)] = retarget_imports(
            render_sample(sample.read_text(encoding="utf-8"), names), pkg
        )

    # 2) 迁移文件
    migration_rel = None
    if db:
        revision = uuid.uuid4().hex[:12]
        migration_rel = f"alembic/versions/{date.today():%Y%m%d}_{revision}_add_{p}.py"
        created[migration_rel] = render_migration(
            names, revision, find_alembic_head(versions_dir)
        )

    conflicts = [rel for rel in created if (project / rel).exists()]
    if conflicts:
        raise GenerateError(f"模块 {p} 已存在，文件冲突：{', '.join(conflicts)}")

    edits = _register_service_and_router(project, pkg, names, db=db)
    if db:
        edits.update(_register_crud(project, pkg, names, template))

    result = ModuleResult(created=sorted(created), modified=sorted(edits))
    if dry_run:
        result.notes.append("dry-run：未写入任何文件")
        return result

    # 全部校验通过后写盘。
    for rel_path, content in created.items():
        _write(project / rel_path, _TextFile(content, "\n"))
    for rel_path, file in edits.items():
        _write(project / rel_path, file)

    if fmt:
        result.notes.append(
            "已用 ruff 整理 import 与格式"
            if _format_files(project, [*result.created, *result.modified])
            else "未能运行 ruff（请先 uv sync），请稍后执行 uv run ruff check --fix . && uv run ruff format ."
        )
    if migration_rel:
        result.notes.append(
            f"迁移文件 {migration_rel} 是按样板表结构手写的：改了模型字段后请用 alembic revision --autogenerate 另起一个迁移"
        )
    return result


def _register_crud(
    project: Path, pkg: str, names: ModuleNames, template: Path
) -> dict[str, _TextFile]:
    p, s, pascal = names.plural, names.singular, names.pascal
    # 3) 修改已有文件：仓储协议、UoW、依赖、路由、模型注册表
    protocol_file = template / "protocol.py"
    protocol_source = (
        protocol_file.read_text(encoding="utf-8") if protocol_file.is_file() else ""
    )
    header_at = protocol_source.find(_SAMPLE_PROTOCOL_HEADER)
    if header_at < 0:
        raise GenerateError("内置样板缺少 ItemRepository 协议，请升级 fastapi-scaffold")
    protocol_lines = render_sample(
        protocol_source[header_at:].rstrip("\n"), names
    ).split("\n")

    edits: dict[str, _TextFile] = {
        rel: _read(project / rel)
        for rel in (
            f"{pkg}/application/ports/repositories.py",
            f"{pkg}/infra/db/unit_of_work.py",
            f"{pkg}/infra/db/models/__init__.py",
        )
    }

    def edit(rel: str, transform) -> None:
        edits[rel].text = transform(edits[rel].text)

    rel = f"{pkg}/application/ports/repositories.py"
    edit(
        rel,
        lambda t: insert_import(t, f"from {pkg}.domain.entities.{s} import {pascal}"),
    )
    edit(
        rel,
        lambda t: insert_before_anchor(
            t, ANCHOR_PROTOCOLS, [*protocol_lines, "", ""], rel
        ),
    )
    edit(
        rel,
        lambda t: insert_before_anchor(
            t, ANCHOR_UOW_ATTRS, [f"    {p}: {pascal}Repository"], rel
        ),
    )

    rel = f"{pkg}/infra/db/unit_of_work.py"
    edit(
        rel,
        lambda t: insert_import(
            t, f"from {pkg}.infra.repositories.{p} import Sql{pascal}Repository"
        ),
    )
    edit(
        rel,
        lambda t: insert_before_anchor(
            t,
            ANCHOR_REPOSITORIES,
            [f"        self.{p} = Sql{pascal}Repository(session)"],
            rel,
        ),
    )

    rel = f"{pkg}/infra/db/models/__init__.py"
    edit(
        rel,
        lambda t: insert_import(
            t, f"from {pkg}.infra.db.models.{s} import {pascal}Model  # noqa: F401"
        ),
    )
    return edits


def _register_service_and_router(
    project: Path, pkg: str, names: ModuleNames, *, db: bool
) -> dict[str, _TextFile]:
    p, s, pascal = names.plural, names.singular, names.pascal
    rel = f"{pkg}/api/dependencies.py"
    path = project / rel
    if not path.is_file():
        raise GenerateError(f"项目缺少 {rel}，无法注册服务依赖")
    dependencies = _read(path)
    route_rel = f"{pkg}/api/router.py"
    router = _read(project / route_rel)

    parameter = "uow: UoWDep" if db else "client: HttpClientDep"
    reader = "uow" if db else f"Http{pascal}Reader(client)"
    if not db:
        dependencies.text = insert_import(
            dependencies.text,
            f"from {pkg}.infra.adapters.{p} import Http{pascal}Reader",
        )
    service_lines = [
        f"async def get_{s}_service({parameter}) -> {pascal}Service:",
        f"    return {pascal}Service({reader})",
        "",
        "",
        f"{pascal}ServiceDep = Annotated[{pascal}Service, Depends(get_{s}_service)]",
        "",
        "",
    ]
    dependencies.text = insert_import(
        dependencies.text,
        f"from {pkg}.application.use_cases.{p} import {pascal}Service",
    )
    if re.search(rf"^async def get_{s}_service\(", dependencies.text, re.M):
        raise GenerateError(f"服务依赖 get_{s}_service 已存在，请指定不同的 --singular")
    dependencies.text = insert_before_anchor(
        dependencies.text, ANCHOR_SERVICES, service_lines, rel
    )

    router.text = add_name_to_import(router.text, f"{pkg}.api.routers", p)
    router.text = insert_before_anchor(
        router.text,
        ANCHOR_ROUTERS,
        [f"api_router.include_router({p}.router)"],
        route_rel,
    )
    return {rel: dependencies, route_rel: router}
