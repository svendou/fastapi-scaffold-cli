"""PyInstaller 入口脚本（避免 __main__ 中的包内导入在打包时出错）。"""

import sys

from fastapi_scaffold_cli.main import main

if __name__ == "__main__":
    sys.exit(main())
