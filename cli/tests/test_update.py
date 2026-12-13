import hashlib
import subprocess
from pathlib import Path

import pytest
from fastapi_scaffold_cli import __version__
from fastapi_scaffold_cli.generator import GenerateError
from fastapi_scaffold_cli.updater import (
    DEFAULT_MIRROR,
    asset_name,
    make_sources,
    parse_version,
    self_update,
)

DIRECT = "https://github.com/svendou/fastapi-scaffold-cli/releases"


class FakeRelease:
    """模拟 GitHub Release：按 URL 返回内容，记录请求顺序；blocked 中的前缀模拟访问失败。"""

    def __init__(
        self, latest: str, program: bytes, *, blocked: tuple[str, ...] = ()
    ) -> None:
        self.latest = latest
        self.program = program
        self.blocked = blocked
        self.requests: list[str] = []

    def __call__(self, url: str, timeout: float) -> bytes:
        self.requests.append(url)
        if url.startswith(self.blocked):
            raise TimeoutError("timed out")
        name = url.rsplit("/", 1)[1]
        if name == "VERSION.txt":
            return f"{self.latest}\n".encode()
        if name == "SHA256SUMS.txt":
            digest = hashlib.sha256(self.program).hexdigest()
            return f"{digest}  {asset_name()}\n".encode()
        if name == asset_name():
            return self.program
        raise OSError(f"404 {url}")


def _bump(version: str) -> str:
    major, minor, patch = parse_version(version)
    return f"{major}.{minor}.{patch + 1}"


def _ok_runner(target: str):
    def runner(cmd, **_kw):
        return subprocess.CompletedProcess(
            cmd, 0, stdout=f"fastapi-scaffold {target}\n", stderr=""
        )

    return runner


def test_parse_version_and_assets() -> None:
    assert parse_version("cli-v0.2.1") == (0, 2, 1)
    assert parse_version("0.10.0") > parse_version("0.9.9")
    with pytest.raises(GenerateError):
        parse_version("latest")
    assert asset_name("Linux", "x86_64") == "fastapi-scaffold-cli-linux-x64"
    assert asset_name("Linux", "aarch64") == "fastapi-scaffold-cli-linux-arm64"
    assert asset_name("Darwin", "arm64") == "fastapi-scaffold-cli-macos-arm64"
    assert asset_name("Windows", "AMD64") == "fastapi-scaffold-cli-windows-x64.exe"
    with pytest.raises(GenerateError, match="uv tool install"):
        asset_name("Darwin", "x86_64")


def test_mirror_source_order() -> None:
    sources = make_sources("0.2.1", "1")
    assert sources.for_program()[0].startswith(DEFAULT_MIRROR)
    assert sources.for_small_files()[0].startswith(f"{DIRECT}/download/cli-v0.2.1")
    assert make_sources(None, None).for_program() == [f"{DIRECT}/latest/download"]


def test_already_latest(tmp_path: Path) -> None:
    fake = FakeRelease(__version__, b"x")
    result = self_update(exe=tmp_path / "fastapi-scaffold", getter=fake)
    assert not result.updated
    assert "已是最新" in result.message


def test_check_only_does_not_download(tmp_path: Path) -> None:
    fake = FakeRelease(_bump(__version__), b"new")
    result = self_update(
        exe=tmp_path / "fastapi-scaffold", check_only=True, getter=fake
    )
    assert not result.updated
    assert _bump(__version__) in result.message
    assert all(url.endswith("VERSION.txt") for url in fake.requests)


def test_update_replaces_executable(tmp_path: Path) -> None:
    exe = tmp_path / "fastapi-scaffold"
    exe.write_bytes(b"old program")
    target = _bump(__version__)
    fake = FakeRelease(target, b"new program")

    result = self_update(exe=exe, getter=fake, runner=_ok_runner(target))
    assert result.updated
    assert exe.read_bytes() == b"new program"
    assert sorted(p.name for p in tmp_path.iterdir() if ".new" in p.name) == []


def test_checksum_mismatch_leaves_program_untouched(tmp_path: Path) -> None:
    exe = tmp_path / "fastapi-scaffold"
    exe.write_bytes(b"old program")
    target = _bump(__version__)

    class Tampered(FakeRelease):
        def __call__(self, url: str, timeout: float) -> bytes:
            data = super().__call__(url, timeout)
            return b"evil" if url.endswith(asset_name()) else data

    with pytest.raises(GenerateError, match="SHA-256"):
        self_update(
            exe=exe, getter=Tampered(target, b"new program"), runner=_ok_runner(target)
        )
    assert exe.read_bytes() == b"old program"


def test_broken_new_binary_is_not_installed(tmp_path: Path) -> None:
    exe = tmp_path / "fastapi-scaffold"
    exe.write_bytes(b"old program")
    target = _bump(__version__)

    def broken(cmd, **_kw):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="cannot execute")

    with pytest.raises(GenerateError, match="无法正常运行"):
        self_update(exe=exe, getter=FakeRelease(target, b"new"), runner=broken)
    assert exe.read_bytes() == b"old program"
    assert [p.name for p in tmp_path.iterdir()] == ["fastapi-scaffold"]


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (
            subprocess.TimeoutExpired(["fastapi-scaffold", "--version"], 120),
            "启动检查超时",
        ),
        (OSError("exec format error"), "无法执行新版本启动检查"),
    ],
)
def test_failed_version_check_keeps_executable(
    tmp_path: Path, failure: Exception, message: str
) -> None:
    exe = tmp_path / "fastapi-scaffold"
    exe.write_bytes(b"old")
    target = _bump(__version__)

    def failed_runner(cmd, **_kw):
        raise failure

    with pytest.raises(GenerateError, match=message):
        self_update(exe=exe, getter=FakeRelease(target, b"new"), runner=failed_runner)
    assert exe.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [exe]


def test_invalid_version_encoding_is_reported() -> None:
    with pytest.raises(GenerateError, match=r"VERSION\.txt.*UTF-8"):
        self_update(exe=None, getter=lambda _url, _timeout: b"\xff")


def test_mirror_checksum_warning_precedes_startup_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exe = tmp_path / "fastapi-scaffold"
    exe.write_bytes(b"old")
    target = _bump(__version__)
    fake = FakeRelease(target, b"new", blocked=(DIRECT,))

    def runner(cmd, **kwargs):
        assert "校验和文件来自镜像" in capsys.readouterr().err
        return _ok_runner(target)(cmd, **kwargs)

    assert self_update(exe=exe, mirror="1", getter=fake, runner=runner).updated


def test_mirror_falls_back_to_direct(tmp_path: Path) -> None:
    exe = tmp_path / "fastapi-scaffold"
    exe.write_bytes(b"old")
    target = _bump(__version__)
    fake = FakeRelease(target, b"new", blocked=(DEFAULT_MIRROR,))

    result = self_update(exe=exe, mirror="1", getter=fake, runner=_ok_runner(target))
    assert result.updated
    assert any(url.startswith(DEFAULT_MIRROR) for url in fake.requests)


def test_direct_failure_suggests_mirror(tmp_path: Path) -> None:
    fake = FakeRelease("9.9.9", b"new", blocked=(DIRECT,))
    with pytest.raises(GenerateError, match="--mirror"):
        self_update(exe=tmp_path / "x", getter=fake)


def test_not_a_binary_install(tmp_path: Path) -> None:
    fake = FakeRelease(_bump(__version__), b"new")
    with pytest.raises(GenerateError, match="uv tool install --force"):
        self_update(exe=None, getter=fake)


def test_pinned_downgrade_and_force(tmp_path: Path) -> None:
    exe = tmp_path / "fastapi-scaffold"
    exe.write_bytes(b"old")
    fake = FakeRelease("0.0.1", b"older")
    result = self_update(exe=exe, to="0.0.1", getter=fake, runner=_ok_runner("0.0.1"))
    assert result.updated and "已切换" in result.message
    assert not any(url.endswith("VERSION.txt") for url in fake.requests)

    same = self_update(exe=exe, to=__version__, getter=FakeRelease(__version__, b"x"))
    assert not same.updated
