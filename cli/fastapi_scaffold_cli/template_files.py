"""模板文件清单：决定脚手架仓库中哪些文件会进入新项目。

被 CLI 运行时、hatch 构建钩子、PyInstaller 打包脚本共用，只依赖标准库。
"""

from collections.abc import Iterator
from fnmatch import fnmatch
from pathlib import Path

# 任意层级出现即排除的目录
EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".idea",
    ".vscode",
    "node_modules",
    "logs",
    "backups",
    "dist",
    "build",
}

# 相对仓库根目录的路径（POSIX 风格），只属于脚手架自身、不应进入新项目
EXCLUDED_PATHS = {
    "cli",
    ".github",
    "README.md",  # 新项目的 README 由 CLI 单独生成
    "install.sh",  # CLI 的安装脚本，不属于业务项目
    "install.ps1",
}

EXCLUDED_FILE_PATTERNS = (".env", "*.db", "*.py[cod]", ".deploy.lock*", "*.spec")


def is_excluded(rel_path: str) -> bool:
    parts = rel_path.split("/")
    if parts[-1].startswith(".env.") and rel_path != ".env.example":
        return True
    if any(part in EXCLUDED_DIRS for part in parts):
        return True
    if any(rel_path == p or rel_path.startswith(p + "/") for p in EXCLUDED_PATHS):
        return True
    return any(fnmatch(parts[-1], pattern) for pattern in EXCLUDED_FILE_PATTERNS)


def iter_template_files(root: Path) -> Iterator[Path]:
    """按路径顺序遍历项目模板的文件。"""
    for path in sorted(root.rglob("*")):
        if path.is_file() and not is_excluded(path.relative_to(root).as_posix()):
            yield path
