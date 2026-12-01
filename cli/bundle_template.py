"""把模板复制到指定目录，供 PyInstaller --add-data 使用：python cli/bundle_template.py build/template"""

import shutil
import sys
from pathlib import Path

CLI_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(CLI_ROOT))

from fastapi_scaffold_cli.template_files import iter_template_files  # noqa: E402


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "build/template").resolve()
    repo_root = CLI_ROOT.parent
    shutil.rmtree(out, ignore_errors=True)
    count = 0
    for path in iter_template_files(repo_root, bundle=True):
        dest = out / path.relative_to(repo_root)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        count += 1
    print(f"bundled {count} template files -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
