import ast
import hashlib
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi_scaffold_cli.generator import GenerateError, ProjectOptions, generate
from fastapi_scaffold_cli.main import main
from fastapi_scaffold_cli.module_generator import (
    ANCHOR_ROUTERS,
    ANCHOR_UOW_ATTRS,
    add_module,
    add_name_to_import,
    build_names,
    infer_singular,
    insert_import,
)
from fastapi_scaffold_cli.module_remover import apply_removal, plan_removal

PORTS = "src/application/ports/repositories"
UOW_PORT = f"{PORTS}/_unit_of_work.py"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    target = tmp_path / "shop-api"
    generate(
        ProjectOptions(
            target=target,
            name="shop-api",
            title="Shop Api",
            port=18089,
            git=False,
            lock=False,
        )
    )
    return target


def _snapshot(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


def _text(project: Path, rel: str) -> str:
    return (project / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("plural", "singular"),
    [
        ("orders", "order"),
        ("categories", "category"),
        ("addresses", "address"),
        ("boxes", "box"),
        ("statuses", "status"),
        ("databases", "database"),
        ("line_items", "line_item"),
        ("status", None),
        ("analysis", None),
    ],
)
def test_infer_singular(plural: str, singular: str | None) -> None:
    assert infer_singular(plural) == singular


def test_build_names_validation() -> None:
    with pytest.raises(GenerateError, match="--singular"):
        build_names("status", None, None)
    assert build_names("status", "status_item", None).pascal == "StatusItem"
    for bad in ("Orders", "1orders", "order-items", "health", "common"):
        with pytest.raises(GenerateError):
            build_names(bad, "x", None)


@pytest.mark.parametrize("db", [False, True])
def test_cli_custom_route_prefix(
    project: Path, capsys: pytest.CaptureFixture[str], db: bool
) -> None:
    before = _snapshot(project)
    args = ["add", "topic_pulses", "--path", str(project), "--no-format"]
    if db:
        args.append("--db")
    assert main([*args, "--dry-run"]) == 0
    assert "/api/v1/topic_pulses" in capsys.readouterr().out
    args.extend(["--route-prefix", "/topics/pulses"])
    assert main([*args, "--dry-run"]) == 0
    assert "/api/v1/topics/pulses" in capsys.readouterr().out
    assert _snapshot(project) == before
    assert main(args) == 0
    assert "/api/v1/topics/pulses" in capsys.readouterr().out
    assert 'prefix="/topics/pulses"' in _text(
        project, "src/api/routers/topic_pulses.py"
    )
    if db:
        assert "/api/v1/topics/pulses/count" in _text(
            project, "tests/test_topic_pulses.py"
        )
    assert (
        main(["remove", "topic_pulses", "--path", str(project), "--yes", "--no-format"])
        == 0
    )
    assert _snapshot(project) == before


def test_invalid_prefix_fails_before_writing(project: Path) -> None:
    before = _snapshot(project)
    names = build_names("orders", None, None)
    for prefix in (
        "",
        "orders",
        "/",
        "/orders/",
        "//orders",
        "/../orders",
        "/orders?q",
        "/{id}",
    ):
        with pytest.raises(GenerateError, match="--route-prefix"):
            add_module(project, names, route_prefix=prefix)
    assert _snapshot(project) == before


@pytest.mark.parametrize("db", [False, True])
def test_add_module_creates_and_registers(project: Path, db: bool) -> None:
    before = _snapshot(project)
    names = build_names("amazon_threads", None, None, db=db)
    result = add_module(project, names, db=db, fmt=False)
    created = {
        "src/api/routers/amazon_threads.py",
        "src/application/dto/amazon_threads.py",
        "src/application/use_cases/amazon_threads.py",
        "tests/test_amazon_threads.py",
    }
    created.update(
        {
            f"{PORTS}/amazon_threads.py",
            "src/domain/entities/amazon_thread.py",
            "src/infra/db/models/amazon_thread.py",
            "src/infra/repositories/amazon_threads.py",
        }
        if db
        else {
            "src/application/ports/amazon_threads.py",
            "src/infra/adapters/amazon_threads.py",
        }
    )

    assert set(result.created) == created
    assert result.modified == (
        [
            "src/api/router.py",
            UOW_PORT,
            "src/infra/db/unit_of_work.py",
        ]
        if db
        else ["src/api/router.py"]
    )
    after = _snapshot(project)
    assert all(
        after[key] == value
        for key, value in before.items()
        if key not in result.modified
    )
    for rel in result.created:
        source = _text(project, rel)
        module = ast.parse(source)
        assert ast.get_docstring(module)
        expected = (
            3
            if rel
            in (
                "src/api/routers/amazon_threads.py",
                f"{PORTS}/amazon_threads.py",
                "src/infra/repositories/amazon_threads.py",
            )
            else 1
        )
        assert len(module.body) == expected
        if "/dto/" in rel or "/domain/entities/" in rel or "/db/models/" in rel:
            assert source.splitlines() == [source.strip()]
            continue
        declaration = module.body[-1]
        lines = source.splitlines()
        if isinstance(declaration, ast.ClassDef):
            start = declaration.end_lineno + 1
            prefix = "    #"
        else:
            start = 2  # 文件说明和空行之后
            prefix = "#"
        assert lines[start].startswith(f"{prefix} 示例："), rel
        example = []
        for line in lines[start + 1 :]:
            if not line.startswith(prefix):
                break
            example.append(line.removeprefix(prefix).removeprefix(" "))
        assert ast.parse("\n".join(example), filename=rel).body

    if db:
        protocol_source = _text(project, f"{PORTS}/amazon_threads.py")
        assert "TODO" not in protocol_source
        protocol = ast.parse(protocol_source).body[-1]
        assert isinstance(protocol, ast.ClassDef)
        assert protocol.name == "AmazonThreadRepository"
        assert isinstance(protocol.bases[0], ast.Name)
        assert protocol.bases[0].id == "Protocol"
        assert len(protocol.body) == 1 and ast.get_docstring(protocol)
        assert "class UnitOfWork" not in _text(project, f"{PORTS}/__init__.py")
        ports = _text(project, UOW_PORT)
        assert (
            "from src.application.ports.repositories.amazon_threads import AmazonThreadRepository"
            in ports
        )
        assert "    amazon_threads: AmazonThreadRepository" in ports
        assert "self.amazon_threads = SqlAmazonThreadRepository(session)" in _text(
            project, "src/infra/db/unit_of_work.py"
        )
        repository = ast.parse(
            _text(project, "src/infra/repositories/amazon_threads.py")
        )
        declaration = repository.body[-1]
        assert isinstance(declaration, ast.ClassDef)
        assert declaration.name == "SqlAmazonThreadRepository"
        assert isinstance(declaration.bases[0], ast.Name)
        assert declaration.bases[0].id == "SqlRepository"
        assert len(declaration.body) == 1 and ast.get_docstring(declaration)

    route = _text(project, "src/api/routers/amazon_threads.py")
    assert (
        'router = APIRouter(prefix="/amazon_threads", tags=["amazon_thread"])' in route
    )
    router = _text(project, "src/api/router.py")
    assert "from src.api.routers import amazon_threads" in router
    assert router.index("amazon_threads.router") < router.index(ANCHOR_ROUTERS)


def test_second_module_sorts_router_imports(project: Path) -> None:
    add_module(project, build_names("orders", None, None), fmt=False)
    add_module(project, build_names("customers", None, None), fmt=False)
    assert "from src.api.routers import customers, orders" in _text(
        project, "src/api/router.py"
    )


def test_compound_name_is_not_substituted_twice(project: Path) -> None:
    result = add_module(project, build_names("line_items", None, None), fmt=False)
    for rel in result.created:
        content = _text(project, rel)
        assert "line_line" not in content
        assert "LineLine" not in content
    assert "定义领域实体" in _text(project, "src/domain/entities/line_item.py")
    assert 'prefix="/line_items"' in _text(project, "src/api/routers/line_items.py")


def test_existing_module_is_rejected_without_changes(project: Path) -> None:
    add_module(project, build_names("orders", None, None), fmt=False)
    before = _snapshot(project)
    with pytest.raises(GenerateError, match="已存在"):
        add_module(project, build_names("orders", None, None), fmt=False)
    assert _snapshot(project) == before


def test_new_project_has_no_business_modules(project: Path) -> None:
    """骨架里没有 auth / items / users；items 只是内置样板，可以作为普通模块名使用。"""
    for rel in (
        "src/api/routers/auth.py",
        "src/api/routers/items.py",
        "src/domain/entities/user.py",
        "src/infra/security",
        "scaffold_samples",
    ):
        assert not (project / rel).exists(), rel
    assert not list((project / "alembic" / "versions").glob("*.py"))
    for name in ("items", "users"):
        add_module(project, build_names(name, None, None), fmt=False)
        assert (project / f"src/api/routers/{name}.py").is_file()


def test_missing_anchor_writes_nothing(project: Path) -> None:
    router = project / "src/api/router.py"
    router.write_text(
        _text(project, "src/api/router.py").replace(f"# {ANCHOR_ROUTERS}", "# removed"),
        encoding="utf-8",
    )
    before = _snapshot(project)
    with pytest.raises(GenerateError, match="锚点"):
        add_module(project, build_names("orders", None, None), fmt=False)
    assert _snapshot(project) == before


def test_db_requires_repository_anchor_before_writing(project: Path) -> None:
    ports = project / UOW_PORT
    ports.write_text(
        ports.read_text(encoding="utf-8").replace(ANCHOR_UOW_ATTRS, "removed"),
        encoding="utf-8",
    )
    names = build_names("orders", None, None)
    before = _snapshot(project)
    with pytest.raises(GenerateError, match="uow-attributes"):
        add_module(project, names, db=True, fmt=False)
    assert _snapshot(project) == before
    assert add_module(project, names, db=False, fmt=False).modified == [
        "src/api/router.py"
    ]


@pytest.mark.parametrize("flat", [False, True])
def test_db_add_preserves_legacy_ports_imports(project: Path, flat: bool) -> None:
    entry = project / f"{PORTS}/__init__.py"
    old = project / f"{PORTS}.py" if flat else entry
    relative = "." if flat else ".."
    (project / UOW_PORT).unlink()
    if flat:
        entry.unlink()
        entry.parent.rmdir()
    old.write_text(
        '"""原有项目的仓储协议。"""\n\n'
        "from typing import Protocol\n\n"
        f"from {relative}marker import Marker\n\n\n"
        "class LegacyRepository(Protocol):\n"
        "    async def get(self) -> Marker: ...\n\n\n"
        "class UnitOfWork(Protocol):\n"
        "    legacy: LegacyRepository\n"
        "    # [scaffold:uow-attributes]\n",
        encoding="utf-8",
    )
    old_text = old.read_text(encoding="utf-8")
    ports = entry.parent.parent
    # CLI 测试环境不安装生成项目的依赖。隔离仓储端口，避免导入 LLM 端口及 Pydantic。
    (ports / "__init__.py").write_text('"""测试项目的端口。"""\n', encoding="utf-8")
    (ports / "marker.py").write_text("Marker = int\n", encoding="utf-8")
    names = build_names("orders", None, None)
    before = _snapshot(project)
    plan = add_module(project, names, dry_run=True)
    moved = f"{PORTS}.py 迁至 {PORTS}/__init__.py"
    assert any(moved in note for note in plan.notes) == flat
    assert _snapshot(project) == before

    add_module(project, names, fmt=False)
    assert not (project / f"{PORTS}.py").exists()
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "from src.application.ports.repositories import LegacyRepository, UnitOfWork; "
            "from src.application.ports.repositories.orders import OrderRepository; "
            "assert UnitOfWork.__annotations__['legacy'] is LegacyRepository; "
            "assert UnitOfWork.__annotations__['orders'] is OrderRepository",
        ],
        cwd=project,
        check=True,
    )
    apply_removal(plan_removal(project, "orders"), fmt=False)
    assert not (entry.parent / "orders.py").exists()
    assert entry.read_text(encoding="utf-8") == old_text.replace(
        f"from {relative}marker", "from ..marker"
    )


def test_repository_paths_cannot_collide(project: Path) -> None:
    names = build_names("repositories", None, None, db=False)
    before = _snapshot(project)
    with pytest.raises(GenerateError, match=r"文件冲突.*ports/repositories\.py"):
        add_module(project, names, db=False, fmt=False)
    assert _snapshot(project) == before

    (project / f"{PORTS}.py").touch()
    before = _snapshot(project)
    with pytest.raises(GenerateError, match="仓储端口路径冲突"):
        add_module(project, build_names("orders", None, None), fmt=False)
    assert _snapshot(project) == before


def test_dry_run_writes_nothing(project: Path) -> None:
    before = _snapshot(project)
    result = add_module(project, build_names("orders", None, None), dry_run=True)
    assert "src/api/routers/orders.py" in result.created
    assert _snapshot(project) == before


def test_crlf_files_stay_crlf(project: Path) -> None:
    router = project / "src/api/router.py"
    router.write_bytes(router.read_bytes().replace(b"\n", b"\r\n"))
    add_module(project, build_names("orders", None, None), fmt=False)
    raw = router.read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n")
    assert b"orders.router" in raw


def test_not_a_project(tmp_path: Path) -> None:
    with pytest.raises(GenerateError, match="不是 fastapi-scaffold"):
        add_module(tmp_path, build_names("orders", None, None))


def test_import_helpers() -> None:
    source = '"""doc"""\n\nimport os\n\nfrom src.a import X\nfrom src.c import Z\n'
    out = insert_import(source, "from src.b import Y")
    assert out.index("src.a") < out.index("src.b") < out.index("src.c")
    assert insert_import(out, "from src.b import Y") == out  # 幂等

    wrapped = add_name_to_import("from pkg import aaaaaaaa, bbbbbbbb\n", "pkg", "cccc")
    assert wrapped == "from pkg import aaaaaaaa, bbbbbbbb, cccc\n"
    long_names = ", ".join(f"name_{i:02d}" for i in range(12))
    assert "from pkg import (\n" in add_name_to_import(
        f"from pkg import {long_names}\n", "pkg", "extra"
    )


def test_cli_add_module(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        [
            "add",
            "--db",
            "orders",
            "--label",
            "订单",
            "--path",
            str(project),
            "--no-format",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "src/api/routers/orders.py" in out
    assert "/api/v1/orders" in out
    assert (project / "tests" / "test_orders.py").is_file()
    assert not list((project / "alembic" / "versions").glob("*_add_orders.py"))


def test_cli_add_module_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["add", "--db", "status", "--path", str(tmp_path)]) == 1
    assert "--singular" in capsys.readouterr().err
    assert main(["add", "orders", "--path", str(tmp_path)]) == 1
    assert "不是 fastapi-scaffold" in capsys.readouterr().err
