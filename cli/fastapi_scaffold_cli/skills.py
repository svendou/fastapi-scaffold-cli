"""skills：把 AGENTS.md 引用的上游规范（FastAPI 官方 SKILL、Python Patterns SKILL）更新到项目本地。

项目的 skills/ 目录里自带一份默认版本（由 new 生成）；之后用 `fastapi-scaffold skills`
重新下载并覆盖，用 `--check` 只检查有没有更新。
"""

from dataclasses import dataclass
from difflib import unified_diff
from http.client import HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi_scaffold_cli.generator import GenerateError
from fastapi_scaffold_cli.module_generator import detect_package
from fastapi_scaffold_cli.updater import Getter, http_get, resolve_mirror

SKILLS_DIR = "skills"

# 名称 → (原始链接，下载地址)
SKILLS: dict[str, tuple[str, str]] = {
    "fastapi": (
        "https://github.com/fastapi/fastapi/blob/master/fastapi/.agents/skills/fastapi/SKILL.md",
        "https://raw.githubusercontent.com/fastapi/fastapi/master/fastapi/.agents/skills/fastapi/SKILL.md",
    ),
    "python-patterns": (
        "https://github.com/affaan-m/ECC/blob/main/skills/python-patterns/SKILL.md",
        "https://raw.githubusercontent.com/affaan-m/ECC/main/skills/python-patterns/SKILL.md",
    ),
}


@dataclass(frozen=True, slots=True)
class SkillStatus:
    name: str
    path: str  # 相对项目根目录
    state: str  # new（本地没有）/ changed（与上游不同）/ same（已是最新）
    written: bool
    diff: str


def _normalize(text: str) -> str:
    return text.replace("\r\n", "\n")


def _download(name: str, url: str, mirror: str | None, getter: Getter) -> str:
    candidates = [f"{mirror}/{url}", url] if mirror else [url]
    errors: list[str] = []
    for candidate in candidates:
        try:
            content = _normalize(getter(candidate, 20).decode("utf-8"))
        except (OSError, HTTPException, UnicodeDecodeError) as exc:
            errors.append(f"{candidate}: {exc}")
            continue
        header = content.split("---\n", 2)
        if (
            len(header) == 3
            and header[0] == ""
            and f"name: {name}" in header[1].splitlines()
        ):
            return content
        errors.append(f"{candidate}: 响应缺少 {name} 的 SKILL.md 文件头")
    hint = "" if mirror else "；GitHub 访问慢时可加 --mirror 使用加速源"
    raise GenerateError(f"下载失败{hint}\n  " + "\n  ".join(errors))


def sync_skills(
    project: Path,
    *,
    check_only: bool = False,
    show_diff: bool = False,
    mirror: str | None = None,
    getter: Getter | None = None,
) -> list[SkillStatus]:
    """下载上游规范并覆盖项目 skills/ 下的本地副本；check_only=True 时只比较不写入。"""
    detect_package(project)  # 不是脚手架项目时直接报错
    getter = getter or http_get
    resolved = resolve_mirror(mirror)
    # 先全部下载成功再写盘：中途失败不会留下新旧混合的状态
    fetched = {
        name: _download(name, raw_url, resolved, getter)
        for name, (_, raw_url) in SKILLS.items()
    }

    results: list[SkillStatus] = []
    pending: dict[Path, str] = {}
    try:
        for name, content in fetched.items():
            rel = f"{SKILLS_DIR}/{name}.md"
            target = project / rel
            try:
                local = target.read_text(encoding="utf-8", errors="replace")
            except FileNotFoundError:
                local, state = "", "new"
            else:
                state = "same" if local == content else "changed"
            diff = ""
            if show_diff and state != "same":
                diff = "\n".join(
                    unified_diff(
                        local.splitlines(),
                        content.splitlines(),
                        rel,
                        f"upstream/{name}.md",
                        lineterm="",
                    )
                )
            written = state != "same" and not (check_only or show_diff)
            if written:
                pending[target] = content
            results.append(SkillStatus(name, rel, state, written, diff))

        if pending:
            directory = project / SKILLS_DIR
            directory.mkdir(exist_ok=True)
            with TemporaryDirectory(dir=directory) as staging:
                for target, content in pending.items():
                    (Path(staging) / target.name).write_text(
                        content, encoding="utf-8", newline="\n"
                    )
                for target in pending:
                    (Path(staging) / target.name).replace(target)
    except OSError as exc:
        raise GenerateError(f"访问本地规范文件失败：{exc}") from exc
    return results
