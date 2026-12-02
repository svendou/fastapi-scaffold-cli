import hashlib
import tomllib
from pathlib import Path

import pytest
from fastapi_scaffold_cli.generator import GenerateError, ProjectOptions, generate
from fastapi_scaffold_cli.main import main
from fastapi_scaffold_cli.module_generator import add_module, build_names
from fastapi_scaffold_cli.module_remover import (
    apply_removal,
    plan_removal,
    remove_class_block,
    remove_function_and_alias,
    remove_import_name,
    remove_line,
)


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


def test_cli_add_and_remove_no_db(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db_file = project / "src/infra/db/unit_of_work.py"
    db_before = db_file.read_bytes()
    router = project / "src/api/router.py"
    dependencies = project / "src/api/dependencies.py"
    before = router.read_bytes(), dependencies.read_bytes()
    args = ["status", "--path", str(project), "--no-format"]

    assert main(["add", *args, "--dry-run"]) == 0
    assert "无数据库" in capsys.readouterr().out
    assert (router.read_bytes(), dependencies.read_bytes()) == before

    assert main(["add", *args]) == 0
    assert "HttpClientDep" in capsys.readouterr().out
    assert db_file.read_bytes() == db_before
    assert not list((project / "alembic/versions").glob("*.py"))
    assert dependencies.read_bytes() == before[1]
    paths = [
        project / relative
        for relative in (
            "src/api/routers/status.py",
            "src/application/ports/status.py",
            "src/infra/adapters/status.py",
        )
    ]
    assert all(path.is_file() for path in paths)

    assert main(["remove", *args, "--yes"]) == 0
    assert all(not path.exists() for path in paths)
    assert (router.read_bytes(), dependencies.read_bytes()) == before


def _snapshot(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


def test_http_preview_manifest_and_reference_scan(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = [
        "add",
        "topic_pulses",
        "--template",
        "http",
        "--path",
        str(project),
        "--route-prefix",
        "/topics/pulses",
        "--no-format",
    ]
    before = _snapshot(project)
    assert main([*args, "--diff"]) == 0
    preview = capsys.readouterr().out
    assert "+++ b/src/api/dependencies.py" in preview
    assert "+async def get_topic_pulses_reader" in preview
    assert "+++ b/.scaffold/modules.toml" in preview
    assert main([*args, "--file", r"src\config\settings.py"]) == 0
    assert "HTTPSettings.upstreams 已存在，无差异" in capsys.readouterr().out
    assert main([*args, "--file", "src/config/misspelled.py"]) == 1
    assert _snapshot(project) == before
    assert main(args) == 0
    assert "HTTP__UPSTREAMS__TOPIC_PULSES" in capsys.readouterr().out
    manifest = project / ".scaffold/modules.toml"
    record = tomllib.loads(manifest.read_text(encoding="utf-8"))["modules"][
        "topic_pulses"
    ]
    assert record["template"] == "http" and record["route_prefix"] == "/topics/pulses"
    assert len(record["files"]) == 6
    config = project / "plugins.toml"
    config.write_text('plugin = "src.api.routers.topic_pulses"\n', encoding="utf-8")
    before_remove = _snapshot(project)
    remove = ["remove", "topic_pulses", "--path", str(project), "--no-format"]
    assert main([*remove, "--file", "src/config/settings.py"]) == 0
    retained = capsys.readouterr().out
    assert "保留 src/config/settings.py（无差异）" in retained
    assert "[http.upstreams] 下的 topic_pulses" in retained
    assert "HTTP__UPSTREAMS__TOPIC_PULSES" in retained
    assert main([*remove, "--file", "src/config/misspelled.py"]) == 1
    assert _snapshot(project) == before_remove
    assert main([*remove, "--diff", "--file", "src/api/dependencies.py"]) == 0
    filtered = capsys.readouterr().out
    assert "--- a/src/api/dependencies.py" in filtered
    assert "--- a/.scaffold/modules.toml" not in filtered
    assert main([*remove, "--diff"]) == 0
    preview = capsys.readouterr().out
    assert (
        preview.index("plugins.toml:1")
        < preview.index("Markdown 文档匹配")
        < preview.index("AGENTS.md:")
    )
    assert "-async def get_topic_pulses_reader" in preview
    assert _snapshot(project) == before_remove
    assert main([*remove, "--yes"]) == 0
    assert not manifest.parent.exists()
    assert _snapshot(project) == {
        **before,
        "plugins.toml": before_remove["plugins.toml"],
    }


def test_remove_warns_about_surviving_imports(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    add_module(
        project, build_names("pinterest_trends", None, None), db=False, fmt=False
    )
    references = (
        "from ..application.ports.pinterest_trends import Reader\n"
        "from src.infra.adapters import pinterest_trends as adapter\n"
        "import src.infra.adapters.pinterest_trends as other\n"
        "# from src.application.ports import pinterest_trends\n"
    )
    custom = project / "src/api/custom.py"
    custom.write_text(references, encoding="utf-8")
    router = project / "src/api/router.py"
    original = (
        router.read_text(encoding="utf-8")
        + "from .routers import pinterest_trends as extra\n"
    )
    router.write_text(original, encoding="utf-8")
    args = ["remove", "pinterest_trends", "--path", str(project), "--no-format"]
    before = _snapshot(project)
    for mode in ("--dry-run", "--yes"):
        assert main([*args, mode]) == 0
        warnings = [
            line.strip()
            for line in capsys.readouterr().out.splitlines()
            if "    ! " in line
        ]
        assert warnings == [
            "! src/api/custom.py:1  src.application.ports.pinterest_trends",
            "! src/api/custom.py:2  src.infra.adapters.pinterest_trends",
            "! src/api/custom.py:3  src.infra.adapters.pinterest_trends",
            f"! src/api/router.py:{len(original.splitlines())}  src.api.routers.pinterest_trends",
        ]
        if mode == "--dry-run":
            assert _snapshot(project) == before
    assert custom.read_text(encoding="utf-8") == references


def _remove(project: Path, plural: str, **kw) -> list[str]:
    return apply_removal(plan_removal(project, plural, **kw), fmt=False)


def test_add_then_remove_restores_project_byte_for_byte(project: Path) -> None:
    before = _snapshot(project)
    add_module(project, build_names("orders", None, "订单"), fmt=False)
    assert _snapshot(project) != before

    _remove(project, "orders")
    assert _snapshot(project) == before


def test_remove_one_of_two_modules_keeps_the_other(project: Path) -> None:
    add_module(project, build_names("orders", None, None), fmt=False)
    after_orders = _snapshot(project)
    add_module(project, build_names("customers", None, None), fmt=False)

    _remove(project, "customers")
    assert _snapshot(project) == after_orders


def _legacy_crud_migration(
    project: Path, module: str, revision: str, down_revision: str | None = None
) -> Path:
    result = add_module(project, build_names(module, None, None), fmt=False)
    # Legacy projects predate module manifests and router markers.
    (project / ".scaffold/modules.toml").unlink()
    ports = project / "src/application/ports/repositories"
    protocol = build_names(module, None, None).pascal + "Repository"
    entry = ports / "_unit_of_work.py"
    entry.write_text(
        entry.read_text(encoding="utf-8").replace(
            f"from src.application.ports.repositories.{module} import {protocol}",
            f"class {protocol}(Protocol):\n    pass\n",
        ),
        encoding="utf-8",
    )
    (ports / f"{module}.py").unlink()
    router = project / next(path for path in result.created if "/api/routers/" in path)
    content = router.read_text(encoding="utf-8")
    router.write_text(
        "\n".join(
            line for line in content.splitlines() if "# [scaffold:module:" not in line
        )
        + "\n",
        encoding="utf-8",
    )
    migration = project / "alembic" / "versions" / f"{revision}_add_{module}.py"
    migration.write_text(
        f"revision = {revision!r}\ndown_revision = {down_revision!r}\n",
        encoding="utf-8",
    )
    return migration


def test_default_keeps_legacy_migration_and_explains_next_step(project: Path) -> None:
    migration = _legacy_crud_migration(project, "orders", "rev1")
    notes = _remove(project, "orders")
    assert migration.is_file()
    assert any("drop orders" in note for note in notes)
    assert not (project / "src/api/routers/orders.py").exists()


def test_purge_refused_when_legacy_migration_is_not_head(project: Path) -> None:
    _legacy_crud_migration(project, "orders", "rev1")
    head = _legacy_crud_migration(project, "customers", "rev2", "rev1")
    before = _snapshot(project)
    with pytest.raises(GenerateError, match="不是当前 alembic head"):
        plan_removal(project, "orders", purge_migration=True)
    assert _snapshot(project) == before
    _remove(project, "customers", purge_migration=True)
    assert not head.exists()


def test_singular_is_read_from_code(project: Path) -> None:
    # movies 按英文规则会推成 movy；add 时用 --singular 指定了 movie，remove 应能自己读出来
    add_module(project, build_names("movies", "movie", None), fmt=False)
    plan = plan_removal(project, "movies")
    assert plan.names.singular == "movie"
    assert "src/domain/entities/movie.py" in plan.delete
    assert not plan.not_found


def test_compound_name(project: Path) -> None:
    before = _snapshot(project)
    add_module(project, build_names("line_items", None, None), fmt=False)
    _remove(project, "line_items")
    assert _snapshot(project) == before


def test_missing_module_and_reserved_names(project: Path) -> None:
    with pytest.raises(GenerateError, match="没有找到模块"):
        plan_removal(project, "orders")
    with pytest.raises(GenerateError, match="内置模块冲突"):
        plan_removal(project, "health")


def test_manual_edits_are_skipped_not_fatal(project: Path) -> None:
    add_module(project, build_names("orders", None, None), fmt=False)
    router = project / "src/api/router.py"
    router.write_text(
        router.read_text(encoding="utf-8").replace(
            "api_router.include_router(orders.router)\n", ""
        ),
        encoding="utf-8",
    )
    plan = plan_removal(project, "orders")
    assert any("include_router(orders.router)" in item for item in plan.not_found)
    apply_removal(plan, fmt=False)
    assert "orders" not in router.read_text(encoding="utf-8")


def test_dry_run_and_confirmation(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    add_module(project, build_names("orders", None, None), fmt=False)
    before = _snapshot(project)

    assert main(["remove", "orders", "--path", str(project), "--dry-run"]) == 0
    assert "src/api/routers/orders.py" in capsys.readouterr().out
    assert _snapshot(project) == before

    # 非交互环境（测试中 stdin 不是终端）且没有 --yes：拒绝执行
    assert main(["remove", "orders", "--path", str(project), "--no-format"]) == 1
    assert "--yes" in capsys.readouterr().err
    assert _snapshot(project) == before

    # 交互环境回答 n：不改动
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt: "n")
    assert main(["remove", "orders", "--path", str(project), "--no-format"]) == 1
    assert _snapshot(project) == before

    monkeypatch.setattr("builtins.input", lambda _prompt: "y")
    assert main(["remove", "orders", "--path", str(project), "--no-format"]) == 0
    assert not (project / "src/api/routers/orders.py").exists()


def test_cli_remove_with_yes(project: Path) -> None:
    add_module(project, build_names("orders", None, None), fmt=False)
    code = main(
        [
            "remove",
            "orders",
            "--path",
            str(project),
            "--yes",
            "--no-format",
        ]
    )
    assert code == 0
    assert not list((project / "alembic" / "versions").glob("*_add_orders.py"))


def test_text_helpers() -> None:
    text, found = remove_import_name("from m import a, b, c\nx = 1\n", "m", "b")
    assert found and text == "from m import a, c\nx = 1\n"
    text, found = remove_import_name("from m import (\n    a,\n    b,\n)\n", "m", "a")
    assert found and text == "from m import b\n"
    text, found = remove_import_name("from m import a  # noqa: F401\ny = 2\n", "m", "a")
    assert found and text == "y = 2\n"
    _, found = remove_import_name("from m import a\n", "m", "z")
    assert not found

    source = (
        "A = 1\n\n\nasync def get_x_service(\n    uow,\n) -> X:\n    return X()\n\n\n"
        "XServiceDep = Annotated[\n    X, Depends(get_x_service)\n]\n\n\n# anchor\n"
    )
    text, found = remove_function_and_alias(
        source, "async def get_x_service(", "XServiceDep ="
    )
    assert found and text == "A = 1\n\n\n# anchor\n"


def test_remove_recognizes_registrations_wrapped_by_ruff() -> None:
    ports = (
        'class ExampleRepository(\n    Protocol\n):\n    """Repository."""\n\n\n'
        "class UnitOfWork(Protocol):\n    example: (\n        ExampleRepository\n    )\n"
        "    other: OtherRepository\n"
    )
    ports, removed = remove_class_block(ports, "class ExampleRepository(Protocol):")
    assert removed
    ports, removed = remove_line(ports, "    example: ExampleRepository")
    assert removed
    assert ports == "class UnitOfWork(Protocol):\n    other: OtherRepository\n"

    uow = (
        "class UnitOfWork:\n    def __init__(self, session):\n"
        "        self.example = SqlExampleRepository(\n            session\n        )\n"
        "        self.other = SqlOtherRepository(session)\n"
    )
    uow, removed = remove_line(
        uow, "        self.example = SqlExampleRepository(session)"
    )
    assert removed
    assert uow.endswith("        self.other = SqlOtherRepository(session)\n")
