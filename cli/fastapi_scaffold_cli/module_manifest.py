"""模块元数据和变更预览。清单只记录 CLI 生成的文件。"""

import json
import re
import tomllib
from difflib import unified_diff
from pathlib import Path

from fastapi_scaffold_cli import __version__
from fastapi_scaffold_cli.generator import GenerateError

MANIFEST = ".scaffold/modules.toml"


def read_manifest(project: Path) -> tuple[str, dict]:
    path = project / MANIFEST
    if path.is_symlink() or path.parent.is_symlink():
        raise GenerateError(f"{MANIFEST} 不能是符号链接")
    if not path.exists():
        return "", {}
    try:
        source = path.read_text(encoding="utf-8")
        entries = tomllib.loads(source).get("modules", {})
        if not isinstance(entries, dict):
            raise ValueError("modules 必须是 TOML 表")
        return source, entries
    except (OSError, ValueError) as exc:
        raise GenerateError(f"无法读取 {MANIFEST}：{exc}") from exc


def add_entry(
    project: Path, module: str, kind: str, singular: str, prefix: str, files: list[str]
) -> str:
    source, entries = read_manifest(project)
    if module in entries:
        raise GenerateError(f"{MANIFEST} 已记录模块 {module}")
    fields = dict(
        template=kind,
        singular=singular,
        route_prefix=prefix,
        template_version=__version__,
        files=files,
    )
    entry = "\n".join(
        f"{key} = {json.dumps(value, ensure_ascii=False)}"
        for key, value in fields.items()
    )
    return (
        source.rstrip() + "\n\n" if source.strip() else ""
    ) + f"[modules.{module}]\n{entry}\n"


def remove_entry(source: str, module: str) -> str:
    pattern = rf"(?ms)^\[modules\.{re.escape(module)}\][ \t]*\n.*?(?=^\[|\Z)"
    result, count = re.subn(pattern, "", source, count=1)
    if not count:
        raise GenerateError(f"{MANIFEST} 中的 {module} 段格式无法更新")
    return result.rstrip() + "\n" if result.strip() else ""


def changes_diff(
    project: Path, changes: dict[str, str | None], file: str | None = None
) -> str:
    if file is not None:
        rel = Path(file.replace("\\", "/")).as_posix()
        if rel not in changes:
            raise GenerateError(f"{file} 不在本次变更中，请使用项目相对路径")
        changes = {rel: changes[rel]}
    chunks = []
    for rel, after in sorted(changes.items()):
        path = project / rel
        before = path.read_text(encoding="utf-8") if path.is_file() else ""
        chunks.extend(
            unified_diff(
                before.splitlines(keepends=True),
                (after or "").splitlines(keepends=True),
                fromfile=f"a/{rel}" if path.exists() else "/dev/null",
                tofile=f"b/{rel}" if after is not None else "/dev/null",
            )
        )
    return "".join(chunks)
