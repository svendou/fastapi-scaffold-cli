"""remove：删除 add 生成的业务模块，并撤销它在已有文件中的注册。

设计要点
    1. 按生成模块时的布局删除模块文件并撤销注册，保留共享包和工作单元
    2. 先在内存中算出全部改动并展示，确认后才写盘
    3. 迁移默认保留：已部署的表需要另写一个删表迁移，不能删历史迁移；
       只有 add 迁移仍是当前 head（说明之后没有任何迁移依赖它）时，才允许 --purge-migration 删除它
    4. 找不到的注册（可能被手动改过）跳过并提示，不报错；但模块完全不存在时报错
"""

import ast
import errno
import os
import re
import shutil
import subprocess
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from importlib.util import resolve_name
from pathlib import Path

from fastapi_scaffold_cli.generator import GenerateError
from fastapi_scaffold_cli.module_generator import (
    COMMON_FILES,
    DB_FILES,
    MODULE_PATTERN,
    NO_DB_FILES,
    REPOSITORY_PORT_FILE,
    ModuleNames,
    _format_files,
    _read,
    _scan_imports,
    _TextFile,
    _write,
    build_names,
    check_project,
    detect_package,
    find_alembic_head,
    repository_ports_path,
)
from fastapi_scaffold_cli.module_http import dependency_block, upstream_hint
from fastapi_scaffold_cli.module_manifest import MANIFEST, read_manifest, remove_entry

_ENTITY_IMPORT = re.compile(r"^from \w+\.domain\.entities\.(\w+) import \w+", re.M)
_NO_DB_MODULE = re.compile(r"^# \[scaffold:no-db-module:([a-z][a-z0-9_]*)\]$", re.M)
_MODULE = re.compile(
    r"^# \[scaffold:module:(db-ports|db-uow|db|no-db|http):([a-z][a-z0-9_]*)\]$", re.M
)


# ------------------------------------------------------------- 文本编辑 ---


def remove_import_name(text: str, module: str, name: str) -> tuple[str, bool]:
    """从 `from module import a, b` 中去掉 name；去掉后为空则删除整条 import。"""
    lines = text.split("\n")
    for imp in _scan_imports(lines):
        if not (imp.is_from and imp.module == module):
            continue
        block = [line.split("#", 1)[0] for line in lines[imp.start : imp.end + 1]]
        body = "\n".join(block).split(" import ", 1)[1]
        names = [
            n.strip()
            for n in body.replace("(", " ")
            .replace(")", " ")
            .replace("\n", " ")
            .split(",")
            if n.strip()
        ]
        if name not in names:
            continue
        remaining = [n for n in names if n != name]
        if not remaining:
            replacement: list[str] = []
        else:
            single = f"from {module} import {', '.join(remaining)}"
            replacement = (
                [single]
                if len(single) <= 88
                else [f"from {module} import (", *[f"    {n}," for n in remaining], ")"]
            )
        start = imp.start
        # 这条 import 独占一段（上下都是空行）时，一并删掉多出来的一个空行，
        # 与 add 在没有同类 import 的文件里“空一行再插入”的做法对称
        if (
            not replacement
            and start > 0
            and not lines[start - 1].strip()
            and imp.end + 1 < len(lines)
            and not lines[imp.end + 1].strip()
        ):
            start -= 1
        lines[start : imp.end + 1] = replacement
        return "\n".join(lines), True
    return text, False


def remove_line(text: str, line: str) -> tuple[str, bool]:
    """删除生成的语句，兼容 Ruff 将它折成多行的情况。"""
    lines = text.split("\n")
    for i, current in enumerate(lines):
        if current.rstrip() == line:
            del lines[i]
            return "\n".join(lines), True
    try:
        expected = ast.parse(line.lstrip()).body[0]
        tree = ast.parse(text)
    except (SyntaxError, IndexError):
        return text, False
    indent = len(line) - len(line.lstrip())
    signature = ast.dump(expected)
    for node in ast.walk(tree):
        if not isinstance(node, type(expected)) or node.col_offset != indent:
            continue
        if (
            ast.dump(node) != signature
            or node.end_lineno is None
            or node.end_col_offset is None
        ):
            continue
        tail = lines[node.end_lineno - 1].encode()[node.end_col_offset :].strip()
        if tail and not tail.startswith(b"#"):
            continue
        del lines[node.lineno - 1 : node.end_lineno]
        return "\n".join(lines), True
    return text, False


def remove_class_block(text: str, header: str) -> tuple[str, bool]:
    """删除以 header 开头的顶层类，连同它后面的空行（直到下一个顶层语句）。"""
    lines = text.split("\n")
    for start, current in enumerate(lines):
        if current.rstrip() == header:
            end = start + 1
            while end < len(lines) and (
                not lines[end].strip() or lines[end][0] in " \t"
            ):
                end += 1
            del lines[start:end]
            return "\n".join(lines), True
    try:
        expected = ast.parse(f"{header}\n    pass").body[0]
        tree = ast.parse(text)
    except (SyntaxError, IndexError):
        return text, False
    if not isinstance(expected, ast.ClassDef):
        return text, False
    for node in tree.body:
        if (
            not isinstance(node, ast.ClassDef)
            or node.name != expected.name
            or node.end_lineno is None
        ):
            continue
        if [ast.dump(base) for base in node.bases] != [
            ast.dump(base) for base in expected.bases
        ]:
            continue
        end = node.end_lineno
        while end < len(lines) and not lines[end].strip():
            end += 1
        start = min(
            (decorator.lineno for decorator in node.decorator_list), default=node.lineno
        )
        del lines[start - 1 : end]
        return "\n".join(lines), True
    return text, False


def remove_function_and_alias(
    text: str, func_prefix: str, alias_prefix: str
) -> tuple[str, bool]:
    """删除 `async def get_x_service(...)` 到 `XServiceDep = ...` 这一段，以及其后最多两行空行。"""
    lines = text.split("\n")
    start = next(
        (i for i, line in enumerate(lines) if line.startswith(func_prefix)), None
    )
    if start is None:
        return text, False
    alias = next(
        (i for i in range(start, len(lines)) if lines[i].startswith(alias_prefix)), None
    )
    if alias is None:
        return text, False
    end = alias
    depth = lines[end].count("[") - lines[end].count("]")
    while depth > 0 and end + 1 < len(lines):  # 别名被格式化成多行时一并删除
        end += 1
        depth += lines[end].count("[") - lines[end].count("]")
    end += 1
    blanks = 0
    while end < len(lines) and not lines[end].strip() and blanks < 2:
        end += 1
        blanks += 1
    del lines[start:end]
    return "\n".join(lines), True


# ------------------------------------------------------------------ 计划 ---


def detect_singular(project: Path, plural: str) -> str | None:
    """从模块仓储文件的 import 中读出实体名（单数），避免英文规则推断出错。"""
    repo = project / detect_package(project) / "infra" / "repositories" / f"{plural}.py"
    if not repo.is_file():
        return None
    match = _ENTITY_IMPORT.search(repo.read_text(encoding="utf-8"))
    return match.group(1) if match else None


def _revision_of(path: Path) -> str | None:
    match = re.search(
        r'^revision\s*(?::[^=\n]+)?=\s*["\']([^"\']+)["\']',
        path.read_text(encoding="utf-8"),
        re.M,
    )
    return match.group(1) if match else None


def _uncommitted(project: Path, files: list[str]) -> list[str]:
    """返回 git 中未提交（修改过或从未提交）的文件；删除它们后无法用 git 找回。"""
    git = shutil.which("git")
    if git is None or not (project / ".git").exists() or not files:
        return []
    try:
        result = subprocess.run(  # noqa: S603
            [git, "status", "--porcelain", "--", *files],
            cwd=project,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return []
    return sorted(
        line[3:].strip() for line in result.stdout.splitlines() if line.strip()
    )


@dataclass(slots=True)
class RemovalPlan:
    project: Path
    names: ModuleNames
    delete: list[str] = field(default_factory=list)
    edits: dict[str, _TextFile] = field(default_factory=dict)
    unregistered: list[str] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)
    migration: str | None = None
    purge_migration: bool = False
    uncommitted: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    shared_settings: str | None = None
    manifest: str | None = None


def _target_imports(
    source: str | bytes, rel: str, targets: set[str]
) -> Iterator[tuple[int, str, str]]:
    """Yield the original line, deleted module and imported name for static imports."""
    package = ".".join(Path(rel).parent.parts)
    for node in ast.walk(ast.parse(source, filename=rel)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in targets:
                    yield alias.lineno, alias.name, alias.asname or alias.name
        elif isinstance(node, ast.ImportFrom):
            try:
                base = resolve_name("." * node.level + (node.module or ""), package)
            except ImportError:
                continue  # Relative import outside the project package.
            for alias in node.names:
                module = base if base in targets else f"{base}.{alias.name}"
                if module in targets:
                    yield alias.lineno, module, alias.asname or alias.name


def removal_import_warnings(plan: RemovalPlan) -> Iterator[str]:
    """Report surviving imports using line numbers from the current working tree."""
    targets = {".".join(Path(rel).with_suffix("").parts) for rel in plan.delete}
    if not targets:
        return
    excluded = {"__pycache__", "venv", "node_modules", "build", "dist", "site-packages"}
    for root, dirs, files in os.walk(plan.project):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in excluded)
        for filename in sorted(files):
            path = Path(root) / filename
            rel = path.relative_to(plan.project).as_posix()
            if path.suffix != ".py" or rel in plan.delete or path.is_symlink():
                continue
            try:
                imports = sorted(_target_imports(path.read_bytes(), rel, targets))
                if imports and rel in plan.edits:
                    # Registration removal consumes the first matching import. Match
                    # surviving occurrences from the end to retain their source lines.
                    remaining = Counter(
                        (module, name)
                        for _, module, name in _target_imports(
                            plan.edits[rel].text, rel, targets
                        )
                    )
                    kept = []
                    for line, module, name in reversed(imports):
                        if remaining[module, name]:
                            kept.append((line, module, name))
                            remaining[module, name] -= 1
                    imports = kept
                for line, module in sorted(
                    {(line, module) for line, module, _ in imports}
                ):
                    yield f"{rel}:{line}  {module}"
            except (OSError, SyntaxError, UnicodeError) as exc:
                yield f"{rel}（无法检查导入：{exc}）"


def plan_removal(
    project: Path,
    plural: str,
    *,
    singular: str | None = None,
    purge_migration: bool = False,
) -> RemovalPlan:
    """plural 为 add 时使用的模块名；单数默认从模块代码中读取，读不到再按英文规则推断。"""
    pkg = detect_package(project)
    if not MODULE_PATTERN.fullmatch(plural):
        build_names(plural, singular, None)
    router_path = project / pkg / "api/routers" / f"{plural}.py"
    router_source = (
        router_path.read_text(encoding="utf-8") if router_path.is_file() else ""
    )
    skeleton = _MODULE.search(router_source)
    no_db_singular = None
    for folder in ("api/routers", "application/ports"):
        path = project / pkg / folder / f"{plural}.py"
        if path.is_file() and (
            match := _NO_DB_MODULE.search(path.read_text(encoding="utf-8"))
        ):
            no_db_singular = match.group(1)
            break
    kind = skeleton.group(1) if skeleton else None
    source, entries = read_manifest(project)
    entry = entries.get(plural)
    if entry is not None:
        kinds = {"db": "db-ports", "minimal": "no-db", "http": "http"}
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("template"), str)
            or entry.get("template") not in kinds
            or not isinstance(entry.get("singular"), str)
            or not isinstance(entry.get("files"), list)
        ):
            raise GenerateError(f"{MANIFEST} 中的 {plural} 记录无效")
        kind = kinds[entry["template"]]
    modern = skeleton is not None or entry is not None
    db = kind not in {"no-db", "http"} if modern else no_db_singular is None
    recorded_singular = skeleton.group(2) if skeleton else no_db_singular
    if entry:
        recorded_singular = entry["singular"]
    if db and not modern:
        check_project(project)
    elif purge_migration:
        raise GenerateError(
            f"模块 {plural} 没有脚手架生成的迁移，无需 --purge-migration"
        )
    if recorded_singular and singular is not None and singular != recorded_singular:
        raise GenerateError(
            f"模块 {plural} 的单数名是 {recorded_singular}，请核对 --singular"
        )
    versions_dir = project / "alembic" / "versions"
    names = build_names(
        plural,
        singular or recorded_singular or detect_singular(project, plural),
        None,
        db=db,
    )
    p, s, pascal = names.plural, names.singular, names.pascal
    plan = RemovalPlan(project=project, names=names)
    if entry:
        plan.manifest = remove_entry(source, plural)

    # 1) 模块文件
    for pattern in COMMON_FILES | (DB_FILES if db else NO_DB_FILES):
        if pattern == REPOSITORY_PORT_FILE and kind != "db-ports":
            continue
        rel = pattern.format(pkg=pkg, s=s, p=p)
        if entry and rel not in entry["files"]:
            continue
        if (project / rel).is_file():
            plan.delete.append(rel)

    # 2) 撤销各版本实际生成的注册。
    router_path = f"{pkg}/api/router.py"
    dependency_path = f"{pkg}/api/dependencies.py"
    uow_path = f"{pkg}/infra/db/unit_of_work.py"
    steps = [
        (
            router_path,
            f"import {p}",
            lambda t: remove_import_name(t, f"{pkg}.api.routers", p),
        ),
        (
            router_path,
            f"include_router({p}.router)",
            lambda t: remove_line(t, f"api_router.include_router({p}.router)"),
        ),
    ]
    if db:
        ports_path = repository_ports_path(project, pkg)
    if kind == "db-ports":
        steps.append(
            (
                ports_path,
                f"import {pascal}Repository",
                lambda t: remove_import_name(
                    t,
                    f"{pkg}.application.ports.repositories.{p}",
                    f"{pascal}Repository",
                ),
            )
        )
    elif kind == "db-uow" or (not modern and db):
        steps.append(
            (
                ports_path,
                f"class {pascal}Repository",
                lambda t: remove_class_block(t, f"class {pascal}Repository(Protocol):"),
            )
        )
    if kind in ("db-ports", "db-uow") or (not modern and db):
        steps.extend(
            [
                (
                    ports_path,
                    f"UnitOfWork.{p}",
                    lambda t: remove_line(t, f"    {p}: {pascal}Repository"),
                ),
                (
                    uow_path,
                    f"import Sql{pascal}Repository",
                    lambda t: remove_import_name(
                        t, f"{pkg}.infra.repositories.{p}", f"Sql{pascal}Repository"
                    ),
                ),
                (
                    uow_path,
                    f"self.{p}",
                    lambda t: remove_line(
                        t, f"        self.{p} = Sql{pascal}Repository(session)"
                    ),
                ),
            ]
        )
    if kind == "http":
        settings_rel = f"{pkg}/config/settings.py"
        if (project / settings_rel).is_file():
            plan.shared_settings = settings_rel
        block = re.compile(
            rf"^# \[scaffold:dependency:{p}\]\n.*?^# \[/scaffold:dependency:{p}\]\n\n*",
            re.M | re.S,
        )
        dep_path = project / dependency_path
        generated = block.search(_read(dep_path).text) if dep_path.is_file() else None
        # Retain customized wiring and its imports for manual cleanup.
        original = dependency_block(p, pascal)

        def wiring_code(text: str) -> str:
            try:
                return ast.dump(ast.parse(text))
            except SyntaxError:
                return ""

        pristine = generated and wiring_code(generated.group()) in (
            wiring_code(original),
            wiring_code(
                original.replace(
                    upstream_hint(p), f"请配置 HTTP__UPSTREAMS__{p.upper()}"
                )
            ),
            wiring_code(dependency_block(p, pascal, legacy=True)),
        )
        if not pristine:
            plan.not_found.append(
                f"{dependency_path}: {pascal}StatusDep 已修改或缺少模块锚点，请手动清理"
            )
    if kind == "http" and pristine:
        for layer, symbol in (
            ("application.ports", f"{pascal}Reader"),
            ("infra.adapters", f"Http{pascal}Reader"),
        ):
            steps.append(
                (
                    dependency_path,
                    f"import {symbol}",
                    lambda t, layer=layer, symbol=symbol: remove_import_name(
                        t, f"{pkg}.{layer}.{p}", symbol
                    ),
                )
            )
        steps.append(
            (
                dependency_path,
                f"{pascal}StatusDep",
                lambda t: block.subn("", t, count=1),
            )
        )
    if not modern:
        steps.extend(
            [
                (
                    dependency_path,
                    f"import {pascal}Service",
                    lambda t: remove_import_name(
                        t, f"{pkg}.application.use_cases.{p}", f"{pascal}Service"
                    ),
                ),
                (
                    dependency_path,
                    f"get_{s}_service / {pascal}ServiceDep",
                    lambda t: remove_function_and_alias(
                        t, f"async def get_{s}_service(", f"{pascal}ServiceDep ="
                    ),
                ),
            ]
        )
        if db:
            steps.extend(
                [
                    (
                        ports_path,
                        f"import {pascal}",
                        lambda t: remove_import_name(
                            t, f"{pkg}.domain.entities.{s}", pascal
                        ),
                    ),
                    (
                        f"{pkg}/infra/db/models/__init__.py",
                        f"import {pascal}Model",
                        lambda t: remove_import_name(
                            t, f"{pkg}.infra.db.models.{s}", f"{pascal}Model"
                        ),
                    ),
                ]
            )
        else:
            steps.append(
                (
                    dependency_path,
                    f"import Http{pascal}Reader",
                    lambda t: remove_import_name(
                        t, f"{pkg}.infra.adapters.{p}", f"Http{pascal}Reader"
                    ),
                )
            )
    for rel, label, transform in steps:
        path = project / rel
        if not path.is_file():
            plan.not_found.append(f"{rel}: {label}")
            continue
        file = plan.edits.get(rel) or _read(path)
        new_text, found = transform(file.text)
        if found:
            file.text = new_text
            plan.edits[rel] = file
            plan.unregistered.append(f"{rel}: {label}")
        else:
            plan.not_found.append(f"{rel}: {label}")

    if modern or not db:
        plan.uncommitted = _uncommitted(project, plan.delete)
        return plan

    if not plan.delete and not plan.unregistered:
        raise GenerateError(
            f"项目中没有找到模块 {p}（单数 {s}）。请确认输入的是 add 时用的模块名，"
            f"如 fastapi-scaffold remove orders；单数不是 {s} 时用 --singular 指定"
        )

    # 3) 迁移
    candidates = sorted(versions_dir.glob(f"*_add_{p}.py"))
    if candidates:
        plan.migration = candidates[-1].relative_to(project).as_posix()
    if purge_migration:
        if plan.migration is None:
            raise GenerateError(
                f"没有找到 {p} 的建表迁移（*_add_{p}.py），无法 --purge-migration"
            )
        revision = _revision_of(project / plan.migration)
        head = find_alembic_head(versions_dir)
        if revision != head:
            raise GenerateError(
                f"{plan.migration} 不是当前 alembic head（head 为 {head}），之后的迁移依赖它，不能删除。"
                "请去掉 --purge-migration，另写一个删表迁移"
            )
        plan.purge_migration = True
        plan.delete.append(plan.migration)

    plan.uncommitted = _uncommitted(project, plan.delete)
    return plan


def apply_removal(plan: RemovalPlan, *, fmt: bool = True) -> list[str]:
    """执行删除计划，返回提示信息。"""
    for rel, file in plan.edits.items():
        _write(plan.project / rel, file)
    for rel in plan.delete:
        (plan.project / rel).unlink()
    if plan.manifest:
        _write(plan.project / MANIFEST, _TextFile(plan.manifest, "\n"))
    elif plan.manifest == "":
        manifest = plan.project / MANIFEST
        manifest.unlink()
        try:
            manifest.parent.rmdir()
        except OSError as exc:
            if exc.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                raise

    notes: list[str] = []
    if fmt and plan.edits:
        notes.append(
            "已用 ruff 整理被修改文件的格式"
            if _format_files(plan.project, sorted(plan.edits))
            else "未能运行 ruff（请先 uv sync），可稍后执行 uv run ruff format ."
        )
    p = plan.names.plural
    if plan.purge_migration:
        notes.append(
            f"已删除建表迁移 {plan.migration}。如果本地数据库已执行过它，"
            f"请先 uv run alembic downgrade -1 再删除，或手动删掉 {p} 表"
        )
    elif plan.migration:
        notes.append(
            f"建表迁移 {plan.migration} 已保留（历史迁移不能删）。"
            f'表 {p} 仍在数据库中：请执行 uv run alembic revision --autogenerate -m "drop {p}" '
            "生成删表迁移并人工检查（需要连接已升级到最新的数据库）；在此之前 alembic check 会提示不一致"
        )
    return notes
