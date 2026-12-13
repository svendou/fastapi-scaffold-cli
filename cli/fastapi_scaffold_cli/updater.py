"""update：把 fastapi-scaffold 自身更新到最新版。

只有通过一键安装脚本 / Release 下载的单文件可执行程序才能自更新；
通过 uv tool 或源码运行时给出对应的升级命令。

流程：读取 Release 中的 VERSION.txt → 下载本平台可执行文件 → 用 SHA256SUMS.txt 校验
→ 先运行新文件的 --version 确认可用 → 再替换当前程序（Windows 先把正在运行的程序改名为 .old）。
"""

import contextlib
import hashlib
import os
import platform
import subprocess
import sys
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from fastapi_scaffold_cli import __version__
from fastapi_scaffold_cli.generator import GenerateError

REPO = "svendou/fastapi-scaffold-cli"
DEFAULT_MIRROR = "https://gh-proxy.com"
SOURCE_INSTALL = (
    f'uv tool install --force "git+https://github.com/{REPO}#subdirectory=cli"'
)

Getter = Callable[[str, float], bytes]


def http_get(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(  # noqa: S310 - 只访问固定的 https 地址
        url, headers={"User-Agent": f"fastapi-scaffold/{__version__}"}
    )
    # timeout 作用于连接和每次读取：下载停滞超过 timeout 秒就放弃，不会无限挂起
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        return response.read()


def parse_version(text: str) -> tuple[int, ...]:
    cleaned = text.strip().removeprefix("cli-v").removeprefix("v")
    parts = cleaned.split(".")
    if not cleaned or not all(part.isdigit() for part in parts):
        raise GenerateError(f"无法识别的版本号：{text.strip()!r}")
    return tuple(int(part) for part in parts)


def asset_name(system: str | None = None, machine: str | None = None) -> str:
    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(
        machine
    )
    if system == "linux" and arch:
        return f"fastapi-scaffold-cli-linux-{arch}"
    if system == "darwin" and arch == "arm64":
        return "fastapi-scaffold-cli-macos-arm64"
    if system == "windows" and arch:
        return "fastapi-scaffold-cli-windows-x64.exe"  # ARM 版 Windows 可运行 x64 程序
    raise GenerateError(
        f"暂不提供 {system}-{machine} 的预编译版本，请改用：{SOURCE_INSTALL}"
    )


def resolve_mirror(mirror: str | None) -> str | None:
    value = mirror if mirror is not None else os.environ.get("FASTAPI_SCAFFOLD_MIRROR")
    if not value:
        return None
    if value.lower() in {"1", "true", "yes"}:
        return DEFAULT_MIRROR
    return value.rstrip("/")


@dataclass(frozen=True, slots=True)
class Sources:
    direct: str
    mirror: str | None

    def for_program(self) -> list[str]:
        """程序文件较大：配置了加速源时优先走加速源，失败回退直连。"""
        if self.mirror:
            return [f"{self.mirror}/{self.direct}", self.direct]
        return [self.direct]

    def for_small_files(self) -> list[str]:
        """版本号与校验和很小：优先直连 GitHub，保证校验和不经过第三方。"""
        if self.mirror:
            return [self.direct, f"{self.mirror}/{self.direct}"]
        return [self.direct]


def make_sources(version: str | None, mirror: str | None) -> Sources:
    if version:
        direct = f"https://github.com/{REPO}/releases/download/cli-v{version}"
    else:
        direct = f"https://github.com/{REPO}/releases/latest/download"
    return Sources(direct=direct, mirror=resolve_mirror(mirror))


def fetch(
    name: str, bases: list[str], timeout: float, getter: Getter
) -> tuple[bytes, str]:
    errors: list[str] = []
    for base in bases:
        try:
            return getter(f"{base}/{name}", timeout), base
        except OSError as exc:  # URLError / HTTPError / 超时都是 OSError
            errors.append(f"{base}: {exc}")
    hint = "" if len(bases) > 1 else "；GitHub 访问慢时可加 --mirror 使用加速源"
    raise GenerateError(f"下载 {name} 失败{hint}\n  " + "\n  ".join(errors))


@dataclass(slots=True)
class UpdateResult:
    current: str
    target: str
    updated: bool
    message: str


def _verify_sha256(data: bytes, sums: bytes, asset: str) -> None:
    expected = None
    for line in sums.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == asset:
            expected = parts[0].lower()
    if expected is None:
        raise GenerateError(f"SHA256SUMS.txt 中没有 {asset}")
    if hashlib.sha256(data).hexdigest() != expected:
        raise GenerateError("SHA-256 校验失败，已放弃更新（当前程序未改动）")


def _replace_executable(exe: Path, new_file: Path) -> None:
    if os.name == "nt":
        # Windows 不能覆盖正在运行的 exe，但可以改名；.old 在下次启动时清理
        old = exe.with_name(exe.name + ".old")
        if old.exists():
            old.unlink()
        os.replace(exe, old)
        try:
            os.replace(new_file, exe)
        except OSError:
            os.replace(old, exe)
            raise
    else:
        os.replace(new_file, exe)  # 同目录内原子替换


def cleanup_old_executable() -> None:
    """Windows 上清理上次更新留下的 .old 文件（失败无所谓，下次再试）。"""
    if getattr(sys, "frozen", False) and os.name == "nt":
        old = Path(sys.executable).with_name(Path(sys.executable).name + ".old")
        with contextlib.suppress(OSError):
            old.unlink(missing_ok=True)


def self_update(
    *,
    exe: Path | None,
    to: str | None = None,
    mirror: str | None = None,
    check_only: bool = False,
    force: bool = False,
    getter: Getter = http_get,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> UpdateResult:
    """exe 为 None 表示不是单文件可执行程序（源码 / uv tool 运行）。"""
    current = __version__
    if to:
        target = ".".join(map(str, parse_version(to)))
    else:
        data, _ = fetch(
            "VERSION.txt", make_sources(None, mirror).for_small_files(), 15, getter
        )
        try:
            target = ".".join(map(str, parse_version(data.decode("utf-8"))))
        except UnicodeDecodeError as exc:
            raise GenerateError("VERSION.txt 不是有效的 UTF-8 文本") from exc

    is_newer = parse_version(target) > parse_version(current)
    if not force and parse_version(target) == parse_version(current):
        return UpdateResult(current, target, False, f"已是最新版本 {current}")
    if not force and not to and not is_newer:
        return UpdateResult(
            current, target, False, f"已是最新版本 {current}（Release 最新为 {target}）"
        )
    if check_only:
        return UpdateResult(
            current,
            target,
            False,
            f"有新版本 {target}（当前 {current}），执行 fastapi-scaffold update 更新",
        )
    if exe is None:
        raise GenerateError(
            "当前通过 Python 环境运行（uv tool / 源码），不能自更新。请执行：\n  "
            + SOURCE_INSTALL
        )

    asset = asset_name()
    sources = make_sources(target, mirror)
    program, _ = fetch(asset, sources.for_program(), 60, getter)
    sums, sums_base = fetch("SHA256SUMS.txt", sources.for_small_files(), 15, getter)
    _verify_sha256(program, sums, asset)

    if sums_base != sources.direct:
        print(
            "警告：校验和文件来自镜像。此校验可检测传输损坏，无法验证发布者身份。",
            file=sys.stderr,
        )

    try:
        # 在同一文件系统中暂存，以便原子替换。每次更新使用独立目录。
        with tempfile.TemporaryDirectory(
            prefix=".fastapi-scaffold-update-",
            dir=exe.parent,
            ignore_cleanup_errors=True,
        ) as temp_dir:
            new_file = Path(temp_dir) / exe.name
            new_file.write_bytes(program)
            new_file.chmod(0o755)
            try:
                check = runner(
                    [str(new_file), "--version"],
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=120,
                )
            except subprocess.TimeoutExpired as exc:
                raise GenerateError("新版本启动检查超时，已放弃更新") from exc
            except OSError as exc:
                raise GenerateError(f"无法执行新版本启动检查：{exc}") from exc
            if (
                check.returncode != 0
                or (check.stdout or "").strip() != f"fastapi-scaffold {target}"
            ):
                raise GenerateError(
                    f"新版本无法正常运行（{(check.stdout or check.stderr or '').strip()}），已放弃更新"
                )
            _replace_executable(exe, new_file)
    except PermissionError as exc:
        hint = (
            "请关闭其它正在运行的 fastapi-scaffold 后重试"
            if os.name == "nt"
            else f"请执行 sudo fastapi-scaffold update（程序位于 {exe}）"
        )
        raise GenerateError(f"没有权限写入 {exe.parent}：{hint}") from exc
    except OSError as exc:
        raise GenerateError(f"更新文件失败：{exc}") from exc

    action = "已更新" if is_newer else "已切换"
    return UpdateResult(
        current, target, True, f"{action}：{current} → {target}（{exe}）"
    )
