"""项目生成逻辑。"""

import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from fastapi_scaffold_cli.template_files import iter_template_files

TEMPLATE_NAME = "fastapi-app"
TEMPLATE_TITLE = "FastAPI App"
TEMPLATE_PORT = "18089"
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")


class GenerateError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ProjectOptions:
    target: Path
    name: str
    title: str
    port: int
    force: bool = False
    git: bool = True
    lock: bool = True


def find_template_dir() -> Path:
    """模板查找顺序：PyInstaller 解包目录 → 安装包内 → 源码仓库（开发模式）。"""
    package_dir = Path(__file__).resolve().parent
    candidates = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "fastapi_scaffold_cli" / "template")
    candidates.append(package_dir / "template")
    candidates.append(package_dir.parents[1])  # cli/fastapi_scaffold_cli → 仓库根目录
    for candidate in candidates:
        if (candidate / "src" / "main.py").is_file() and (
            candidate / "AGENTS.md"
        ).is_file():
            return candidate
    raise GenerateError("找不到内置模板，请重新安装 fastapi-scaffold")


def _replace_tokens(text: str, opts: ProjectOptions) -> str:
    return (
        text.replace(TEMPLATE_NAME, opts.name)
        .replace(TEMPLATE_NAME.replace("-", "_"), opts.name.replace("-", "_"))
        .replace(TEMPLATE_TITLE, opts.title)
        .replace(TEMPLATE_PORT, str(opts.port))
    )


def render_agents(project: Path, template: str) -> str:
    """渲染项目规范，沿用已有项目的名称、展示名和端口。"""
    try:
        metadata = tomllib.loads(
            (project / "pyproject.toml").read_text(encoding="utf-8")
        )
        config = tomllib.loads((project / "config.toml").read_text(encoding="utf-8"))
        name = metadata["project"]["name"]
    except (OSError, KeyError, tomllib.TOMLDecodeError) as exc:
        raise GenerateError(f"无法读取 {project} 的项目名称或配置：{exc}") from exc

    opts = ProjectOptions(
        target=project,
        name=name,
        title=config.get("app", {}).get("name", TEMPLATE_TITLE),
        port=config.get("server", {}).get("port", int(TEMPLATE_PORT)),
    )
    return _replace_tokens(template, opts)


def _copy_template(template: Path, opts: ProjectOptions) -> int:
    count = 0
    for src in iter_template_files(template):
        relative = src.relative_to(template)
        dest = opts.target / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        if relative.parts[0] == "skills":
            shutil.copy(src, dest)
            count += 1
            continue
        raw = src.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            dest.write_bytes(raw)  # 二进制文件原样复制
        else:
            if relative == Path("uv.lock"):
                # 锁文件只需要同步根包名，保留第三方包名、URL 和哈希。
                text = text.replace(
                    f'name = "{TEMPLATE_NAME}"\n', f'name = "{opts.name}"\n', 1
                )
            else:
                text = _replace_tokens(text, opts)
            # newline="" 保留模板中的 LF，不让 Windows 改写成 CRLF
            dest.write_text(text, encoding="utf-8", newline="")
        shutil.copymode(src, dest)
        count += 1
        if relative == Path(".env.example"):
            env = opts.target / ".env"
            if not env.exists():
                shutil.copy(dest, env)
                count += 1
    return count


def _write_readme(opts: ProjectOptions) -> None:
    readme = f"""# {opts.title}

> 由 fastapi-scaffold 生成。架构说明、开发规范、常用命令见 [AGENTS.md](AGENTS.md)。
> 本文件归业务所有，可以随意改写；脚手架规范只维护在 AGENTS.md 中。

## 快速开始

新建项目时会生成本地 .env。克隆已有项目时，先将 .env.example 复制为 .env，再按需填写配置。

```bash
uv sync
uv run python -m src.main
```

- 接口文档：http://localhost:{opts.port}/docs
- 健康检查：http://localhost:{opts.port}/health/ready

本地开发规范随项目保存在 `skills/fastapi.md` 和 `skills/python-patterns.md`。
在项目根目录执行 `fastapi-scaffold skills` 可下载上游版本并覆盖这两份文件。

## 新增业务模块

项目骨架里没有任何业务模块（没有登录、用户、示例数据）。需要时在项目根目录用命令生成：

```bash
fastapi-scaffold add amazon_trends         # 无数据库模块骨架
fastapi-scaffold add --db orders --label 订单  # 数据库模块骨架
```

运行 `fastapi-scaffold agents` 联网预览规范更新，确认后用 `fastapi-scaffold agents --write` 更新本项目的 `AGENTS.md`。
详见 [AGENTS.md](AGENTS.md) 第 4 节。

## 数据库 / Redis（默认不使用，按需开启）

项目只负责连接和使用，不会创建或启动数据库，启动时也不会建表。需要时：

1. 在 `config.toml` 中打开开关：

```toml
[database]
enabled = true

[redis]
enabled = true
```

2. 在 `.env` 中填写连接地址：

```bash
DATABASE__URL=postgresql+asyncpg://user:password@host:5432/dbname
# MySQL：DATABASE__URL=mysql+aiomysql://user:password@host:3306/dbname?charset=utf8mb4
REDIS__URL=redis://:password@host:6379/0
```

表结构由本项目管理时，执行 `uv run alembic upgrade head` 建表；连接已有的库则不需要。

## 按需启用大模型

`config.toml` 的 `[llm]` 默认使用 `enabled = false`。需要调用大模型时，改为
`enabled = true`，取消注释所需的 `[llm.models.<名称>]` 配置，并在 `.env` 填写对应的
`LLM__MODELS__<名称大写>__API_KEY`。重启服务后即可通过 `LanguageModelDep` 使用。
"""
    (opts.target / "README.md").write_text(readme, encoding="utf-8", newline="")


def run_command(cmd: list[str], cwd: Path) -> bool:
    try:
        subprocess.run(cmd, cwd=cwd, check=True, capture_output=True)  # noqa: S603
    except (OSError, subprocess.CalledProcessError):
        return False
    return True


def generate(opts: ProjectOptions) -> list[str]:
    """生成项目，返回需要提示用户的注意事项。"""
    if not NAME_PATTERN.match(opts.name):
        raise GenerateError(
            "项目名只能包含小写字母、数字和连字符，且以字母开头，如 order-service"
        )
    if opts.target.exists() and any(opts.target.iterdir()) and not opts.force:
        raise GenerateError(f"目录 {opts.target} 非空，使用 --force 覆盖")

    template = find_template_dir()
    opts.target.mkdir(parents=True, exist_ok=True)
    count = _copy_template(template, opts)
    _write_readme(opts)

    notes = [f"已生成 {count + 1} 个文件（含 .env，按需填写）"]
    if opts.lock:
        if (template / "uv.lock").is_file():
            notes.append("已使用内置 uv.lock")
        elif (uv := shutil.which("uv")) and run_command([uv, "lock"], opts.target):
            notes.append("已执行 uv lock")
        else:
            notes.append("未能生成 uv.lock，请在项目目录通过 uv sync 安装依赖")
    git = shutil.which("git")
    if opts.git and git and not (opts.target / ".git").exists():
        ok = run_command([git, "init", "-b", "main"], opts.target)
        # Windows 上没有可执行位，需要显式写进 git 索引，部署到 Linux 后才能直接执行
        ok = ok and run_command([git, "add", "-A"], opts.target)
        ok = ok and run_command(
            [git, "update-index", "--chmod=+x", "deploy.sh"], opts.target
        )
        notes.append(
            "已初始化 git 仓库并暂存全部文件" if ok else "git 初始化失败，请手动执行"
        )
    return notes
