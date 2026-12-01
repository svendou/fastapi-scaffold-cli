from pathlib import Path

import pytest
from fastapi_scaffold_cli import skills as skills_module
from fastapi_scaffold_cli.generator import GenerateError, ProjectOptions, generate
from fastapi_scaffold_cli.main import main
from fastapi_scaffold_cli.skills import SKILLS, sync_skills
from fastapi_scaffold_cli.updater import Getter


@pytest.fixture
def project(tmp_path: Path) -> Path:
    target = tmp_path / "shop-api"
    generate(
        ProjectOptions(
            target=target,
            name="shop-api",
            title="Shop",
            port=18089,
            git=False,
            lock=False,
        )
    )
    return target


def _getter(contents: dict[str, str], calls: list[str] | None = None) -> Getter:
    """按下载地址返回内容的假下载函数；地址以 raw_url 结尾即可（加速源会加前缀）。"""

    def get(url: str, timeout: float) -> bytes:
        if calls is not None:
            calls.append(url)
        for raw in contents:
            if url.endswith(raw):
                return contents[raw].encode("utf-8")
        raise OSError("unexpected url")

    return get


def _upstream(text: str) -> dict[str, str]:
    return {
        raw: f"---\nname: {name}\n---\n{text} {name}\n"
        for name, (_, raw) in SKILLS.items()
    }


def test_new_project_ships_default_skills(project: Path) -> None:
    for name in SKILLS:
        assert (project / "skills" / f"{name}.md").stat().st_size > 1000


def test_update_overwrites_local_copy(project: Path) -> None:
    results = sync_skills(project, getter=_getter(_upstream("v2")))
    assert {r.state for r in results} == {"changed"}
    assert (project / "skills/fastapi.md").read_text(encoding="utf-8") == _upstream(
        "v2"
    )[SKILLS["fastapi"][1]]

    # 再执行一次：内容相同，不再写入
    results = sync_skills(project, getter=_getter(_upstream("v2")))
    assert {r.state for r in results} == {"same"} and not any(
        r.written for r in results
    )


def test_check_does_not_write(project: Path) -> None:
    before = (project / "skills/fastapi.md").read_bytes()
    results = sync_skills(project, check_only=True, getter=_getter(_upstream("v2")))
    assert {r.state for r in results} == {"changed"} and not any(
        r.written for r in results
    )
    assert (project / "skills/fastapi.md").read_bytes() == before


def test_missing_local_copy_is_created(project: Path) -> None:
    (project / "skills/python-patterns.md").unlink()
    results = {r.name: r for r in sync_skills(project, getter=_getter(_upstream("v2")))}
    assert results["python-patterns"].state == "new"
    assert (project / "skills/python-patterns.md").is_file()


def test_download_failure_writes_nothing(project: Path) -> None:
    contents = _upstream("v2")
    contents.pop(SKILLS["python-patterns"][1])  # 第二个下载失败
    before = (project / "skills/fastapi.md").read_bytes()
    with pytest.raises(GenerateError, match="下载失败"):
        sync_skills(project, getter=_getter(contents))
    assert (project / "skills/fastapi.md").read_bytes() == before


def test_mirror_is_tried_first_then_direct(project: Path) -> None:
    calls: list[str] = []
    raw = SKILLS["fastapi"][1]

    def flaky(url: str, timeout: float) -> bytes:
        calls.append(url)
        if url.startswith("https://gh-proxy.com/"):
            raise OSError("mirror down")
        return _getter(_upstream("v3"))(url, timeout)

    sync_skills(project, mirror="1", getter=flaky)
    assert calls[:2] == [f"https://gh-proxy.com/{raw}", raw]


def test_not_a_project(tmp_path: Path) -> None:
    with pytest.raises(GenerateError, match="不是 fastapi-scaffold"):
        sync_skills(tmp_path, getter=_getter(_upstream("v2")))


def test_cli_skills(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(skills_module, "http_get", _getter(_upstream("v2")))
    before = (project / "skills/fastapi.md").read_bytes()
    assert main(["skills", "--diff", "--path", str(project)]) == 1
    assert "+v2 fastapi" in capsys.readouterr().out
    assert (project / "skills/fastapi.md").read_bytes() == before
    assert main(["skills", "--check", "--path", str(project)]) == 1
    assert "有更新" in capsys.readouterr().out
    assert main(["skills", "--path", str(project)]) == 0
    assert "已覆盖" in capsys.readouterr().out
    assert main(["skills", "--check", "--path", str(project)]) == 0
