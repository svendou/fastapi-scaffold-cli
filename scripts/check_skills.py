"""检查 AGENTS.md 引用的上游 skill 是否有更新（仅依赖标准库，Windows / Linux / macOS 通用）。

用法：
    python scripts/check_skills.py            # 对比哈希，有更新时退出码为 1
    python scripts/check_skills.py --diff     # 同时输出与本地快照的差异
    python scripts/check_skills.py --update   # 同步规范后，刷新哈希与快照

退出码：0 无更新 / 1 有更新 / 2 网络错误
"""

import argparse
import difflib
import hashlib
import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCK_FILE = HERE / "skills.lock.json"
SNAPSHOT_DIR = HERE / "skill_snapshots"


def fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "skills-checker"})  # noqa: S310
    with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
        return response.read().decode("utf-8")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="写入最新哈希与快照")
    parser.add_argument("--diff", action="store_true", help="输出与快照的差异")
    args = parser.parse_args()

    lock = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
    changed = False
    for name, entry in lock["skills"].items():
        try:
            content = fetch(entry["raw_url"])
        except OSError as exc:
            print(f"[网络错误] {name}: {exc}", file=sys.stderr)
            return 2
        digest = hashlib.sha256(content.encode()).hexdigest()
        snapshot = SNAPSHOT_DIR / f"{name}.md"

        if digest == entry.get("sha256"):
            print(f"[无更新] {name}  (校验于 {entry.get('checked_at')})")
        else:
            changed = True
            print(f"[有更新] {name}\n  原始链接：{entry['url']}")
            if args.diff and snapshot.is_file():
                old = snapshot.read_text(encoding="utf-8").splitlines()
                diff = difflib.unified_diff(
                    old, content.splitlines(), "snapshot", "upstream", lineterm=""
                )
                print("\n".join(diff))

        if args.update:
            SNAPSHOT_DIR.mkdir(exist_ok=True)
            snapshot.write_text(content, encoding="utf-8", newline="\n")
            entry["sha256"] = digest
            entry["checked_at"] = date.today().isoformat()

    if args.update:
        LOCK_FILE.write_text(
            json.dumps(lock, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",  # Windows 上也保持 LF，与 .gitattributes 一致
        )
        print("已更新 skills.lock.json 与快照，请对照差异同步 AGENTS.md 第二、三节")
        return 0
    if changed:
        print("\n上游有更新：用 --diff 查看差异，同步 AGENTS.md 后执行 --update")
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
