"""删除前查找文本中可能指向模块的名称、路径和导入字符串。"""

import ast
import os
import re
from collections.abc import Iterator
from difflib import SequenceMatcher
from pathlib import Path

EXCLUDED_DIRS = {
    "__pycache__",
    "venv",
    "node_modules",
    "build",
    "dist",
    "site-packages",
    ".git",
    ".venv",
    ".ruff_cache",
    ".pytest_cache",
    ".mypy_cache",
    ".scaffold",
    ".tox",
    ".nox",
    ".uv-cache",
}


def project_files(project: Path) -> Iterator[Path]:
    for root, dirs, files in os.walk(project):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
        for name in sorted(files):
            path = Path(root) / name
            if path.is_file() and not path.is_symlink():
                yield path


def possible_references(
    project: Path, module: str, deleted: list[str], edited: dict[str, str]
) -> Iterator[tuple[str, str]]:
    terms = {module}
    for rel in deleted:
        terms.update(
            (rel, rel.replace("/", "\\"), rel.removesuffix(".py").replace("/", "."))
        )
    pattern = re.compile(
        r"(?<!\w)(?:"
        + "|".join(re.escape(term) for term in sorted(terms, key=len, reverse=True))
        + r")(?!\w)"
    )
    for path in project_files(project):
        rel = path.relative_to(project).as_posix()
        if rel in deleted:
            continue
        try:
            with path.open("rb") as stream:
                sample = stream.read(8192)
                if b"\x00" in sample:
                    continue
                stream.seek(0)
                lines = stream.read().decode("utf-8-sig").splitlines()
        except (OSError, UnicodeError):
            continue
        # Apply the previewed edits before reporting text references. Keep the
        # current working-tree line numbers so the user can navigate to them.
        surviving: set[int] | None = None
        if rel in edited:
            surviving = set()
            for start, _, length in SequenceMatcher(
                None, lines, edited[rel].splitlines(), autojunk=False
            ).get_matching_blocks():
                surviving.update(range(start + 1, start + length + 1))
        import_lines: set[int] = set()
        if path.suffix == ".py":
            try:
                for node in ast.walk(ast.parse("\n".join(lines))):
                    if isinstance(node, (ast.Import, ast.ImportFrom)):
                        import_lines.update(
                            range(node.lineno, (node.end_lineno or node.lineno) + 1)
                        )
            except SyntaxError:
                pass  # The static scan reports parse errors separately.
        for number, line in enumerate(lines, 1):
            if number in import_lines or (
                surviving is not None and number not in surviving
            ):
                continue
            if match := pattern.search(line):
                yield reference_category(path), f"{rel}:{number}  {match.group()}"


def reference_category(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".md", ".markdown", ".mdown"}:
        return "Markdown 文档匹配"
    if (
        suffix in {".toml", ".yaml", ".yml", ".json", ".ini", ".cfg", ".conf", ".env"}
        or path.name == ".env"
        or path.name.startswith(".env.")
    ):
        return "配置"
    if suffix in {".py", ".pyi", ".sh", ".ps1", ".js", ".ts", ".sql"}:
        return "源码"
    return "其他文本"
