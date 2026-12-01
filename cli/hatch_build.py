"""hatch 构建钩子：把仓库根目录的脚手架文件打进 wheel/sdist 的 fastapi_scaffold_cli/template/。"""

import sys
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class TemplateBuildHook(BuildHookInterface):
    PLUGIN_NAME = "template"

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if version == "editable":
            return  # 开发模式下运行时直接读取仓库根目录，无需复制模板
        cli_root = Path(self.root)
        if (cli_root / "fastapi_scaffold_cli" / "template").is_dir():
            return  # 从 sdist 构建：模板已在包内

        sys.path.insert(0, str(cli_root))
        from fastapi_scaffold_cli.template_files import iter_template_files

        repo_root = cli_root.parent
        for path in iter_template_files(repo_root, bundle=True):
            rel = path.relative_to(repo_root).as_posix()
            build_data["force_include"][str(path)] = (
                f"fastapi_scaffold_cli/template/{rel}"
            )
