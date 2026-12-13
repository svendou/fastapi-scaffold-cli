from dataclasses import replace
from pathlib import Path

import pytest
from fastapi_scaffold_cli import generator, updater
from fastapi_scaffold_cli.generator import GenerateError, ProjectOptions, generate
from fastapi_scaffold_cli.main import main
from fastapi_scaffold_cli.template_files import iter_template_files


def _opts(target: Path, **kw) -> ProjectOptions:
    return ProjectOptions(
        target=target,
        name=kw.get("name", "order-service"),
        title=kw.get("title", "Order Service"),
        port=kw.get("port", 19001),
        force=kw.get("force", False),
        git=False,
        lock=False,
    )


def test_generate_project(tmp_path: Path) -> None:
    target = tmp_path / "order-service"
    generate(_opts(target))

    assert (target / "src" / "main.py").is_file()
    assert (target / "AGENTS.md").is_file()
    assert (target / ".gitattributes").is_file()
    # 脚手架自身的文件不进入新项目
    assert not (target / "cli").exists()
    assert not (target / ".github").exists()
    # 骨架里没有 auth / items / users 业务模块
    assert not (target / "scaffold_samples").exists()
    for rel in (
        "src/api/routers/auth.py",
        "src/api/routers/items.py",
        "src/domain/entities/user.py",
        "src/infra/security",
        "tests/test_auth.py",
        "tests/test_items.py",
    ):
        assert not (target / rel).exists(), rel
    assert (target / "alembic" / "versions").is_dir()

    pyproject = (target / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "order-service"' in pyproject
    assert "19001" in (target / "config.toml").read_text(encoding="utf-8")
    assert "Order Service" in (target / "README.md").read_text(encoding="utf-8")

    env = (target / ".env").read_text(encoding="utf-8")
    assert (target / ".env.example").read_bytes() == (target / ".env").read_bytes()
    assert "APP__ENV=dev" in env
    assert """CORS_ORIGINS='["*"]'""" in env.splitlines()
    assert "AUTH__" not in env  # 骨架不含登录，也就没有登录密钥
    # 模板中的 LF 换行被保留
    assert b"\r\n" not in (target / "deploy.sh").read_bytes()


def test_refuses_non_empty_dir(tmp_path: Path) -> None:
    (tmp_path / "x.txt").write_text("x")
    with pytest.raises(GenerateError):
        generate(_opts(tmp_path))
    env = tmp_path / ".env"
    env.write_text("APP__ENV=prod\n", encoding="utf-8")
    generate(_opts(tmp_path, force=True))
    assert env.read_text(encoding="utf-8") == "APP__ENV=prod\n"


def test_generate_reuses_bundled_lock_without_running_uv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_command(cmd: list[str], cwd: Path) -> bool:
        pytest.fail(f"Unexpected command in {cwd}: {cmd}")

    monkeypatch.setattr(generator.shutil, "which", lambda name: name)
    monkeypatch.setattr(generator, "run_command", unexpected_command)
    target = tmp_path / "order-service"
    bundled_lock = (generator.find_template_dir() / "uv.lock").read_bytes()

    notes = generate(replace(_opts(target), lock=True))

    assert "已使用内置 uv.lock" in notes
    assert (target / "uv.lock").read_bytes() == bundled_lock.replace(
        b'name = "fastapi-app"\n', b'name = "order-service"\n', 1
    )


def test_only_env_example_can_be_bundled(tmp_path: Path) -> None:
    for name in (".env", ".env.local", ".env.production", ".env.example"):
        (tmp_path / name).touch()
    assert list(iter_template_files(tmp_path)) == [tmp_path / ".env.example"]


def test_invalid_name(tmp_path: Path) -> None:
    with pytest.raises(GenerateError):
        generate(_opts(tmp_path / "a", name="Bad_Name"))


def test_cli_entry(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["new", str(tmp_path / "demo-api"), "--no-git", "--no-lock"])
    assert code == 0
    assert "demo-api" in capsys.readouterr().out
    assert (tmp_path / "demo-api" / "uv.lock").is_file()


def test_agents_previews_before_replacing_managed_doc(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "order-service"
    generate(_opts(target))
    agents = target / "AGENTS.md"
    readme = target / "README.md"
    readme_before = readme.read_bytes()
    bundled = agents.read_text(encoding="utf-8")
    remote = "# AGENTS.md\n\n仓库规范更新。\n\nfastapi-app 使用端口 18089。\n"

    def get_latest(url: str, timeout: float) -> bytes:
        assert url.startswith(
            "https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/refs/heads/main/AGENTS.md?sync="
        )
        return remote.encode()

    monkeypatch.setattr(updater, "http_get", get_latest)
    args = ["agents", "--path", str(target)]
    assert main([*args, "--offline", "--check"]) == 0
    assert main([*args, "--check"]) == 1

    agents.write_text("# 本地规则\n", encoding="utf-8")
    assert main([*args, "--check"]) == 1
    assert main(args) == 0
    output = capsys.readouterr().out
    assert "-# 本地规则" in output
    assert "+仓库规范更新。" in output
    assert agents.read_text(encoding="utf-8") == "# 本地规则\n"

    assert main([*args, "--write"]) == 0
    assert agents.read_text(encoding="utf-8") == remote.replace(
        "fastapi-app", "order-service"
    ).replace("18089", "19001")
    assert main([*args, "--check"]) == 0
    remote = remote.replace("仓库规范更新", "仓库文档再次更新")
    assert main([*args, "--check"]) == 1
    assert readme.read_bytes() == readme_before

    assert main([*args, "--offline", "--write"]) == 0
    assert agents.read_text(encoding="utf-8") == bundled


@pytest.mark.parametrize("response", [OSError("network down"), b"<html>error</html>"])
def test_agents_does_not_write_when_remote_document_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, response: OSError | bytes
) -> None:
    target = tmp_path / "order-service"
    generate(_opts(target))
    path = target / "AGENTS.md"
    before = path.read_bytes()

    def broken_download(url: str, timeout: float) -> bytes:
        if isinstance(response, OSError):
            raise response
        return response

    monkeypatch.setattr(updater, "http_get", broken_download)
    assert main(["agents", "--path", str(target), "--write"]) == 1
    assert path.read_bytes() == before


def test_cli_command_in_docs_is_not_rewritten(tmp_path: Path) -> None:
    """AGENTS.md 里写的是 CLI 命令名，不能被当成模板占位符替换成项目名（曾经的 bug）。"""
    target = tmp_path / "order-service"
    generate(_opts(target))

    agents = (target / "AGENTS.md").read_text(encoding="utf-8")
    assert "fastapi-scaffold add --db orders" in agents
    assert "order-service/" in agents  # 目录树标题被替换成了项目名
    assert "order-service add " not in agents

    # 模板占位符不能残留在任何文本文件里
    for path in target.rglob("*"):
        if path.is_file() and path.suffix in {
            ".py",
            ".toml",
            ".yml",
            ".sh",
            ".md",
            ".lock",
            ".example",
        }:
            text = path.read_text(encoding="utf-8")
            assert "fastapi-app" not in text, path
            assert "FastAPI App" not in text, path


def test_new_project_does_not_require_database(tmp_path: Path) -> None:
    target = tmp_path / "plain-api"
    generate(_opts(target))
    env = (target / ".env").read_text(encoding="utf-8")
    assert "POSTGRES_PASSWORD" not in env
    assert "\nDATABASE__URL=" not in env  # 只以注释形式出现
    config = (target / "config.toml").read_text(encoding="utf-8")
    assert "[database]\nenabled = false" in config
    compose = (target / "compose.yml").read_text(encoding="utf-8")
    assert "postgres" not in compose and "image: redis" not in compose
