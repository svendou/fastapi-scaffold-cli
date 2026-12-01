import hashlib
import re
from pathlib import Path

import pytest
from fastapi_scaffold_cli.generator import GenerateError, ProjectOptions, generate
from fastapi_scaffold_cli.main import main
from fastapi_scaffold_cli.module_generator import (
    ANCHOR_ROUTERS,
    add_module,
    add_name_to_import,
    build_names,
    infer_singular,
    insert_import,
)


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


def test_add_module_creates_and_registers(project: Path) -> None:
    names = build_names("orders", None, "订单")
    result = add_module(project, names, fmt=False)

    assert result.created == sorted(
        [
            "src/domain/entities/order.py",
            "src/application/dto/orders.py",
            "src/application/use_cases/orders.py",
            "src/infra/db/models/order.py",
            "src/infra/repositories/orders.py",
            "src/api/routers/orders.py",
            "tests/test_orders.py",
            next(c for c in result.created if c.endswith("_add_orders.py")),
        ]
    )

    # 生成的每个 Python 文件语法正确，且不残留样板文案
    for rel in result.created:
        content = _text(project, rel)
        compile(content, rel, "exec")
        assert "示例" not in content
        assert "物品" not in content
        assert "Item" not in content.replace("LineItem", "")

    assert '__tablename__ = "orders"' in _text(project, "src/infra/db/models/order.py")
    assert "订单" in _text(project, "src/api/routers/orders.py")

    # 通用分页字段 items 不能被当成业务名替换
    assert "items=[OrderOut" in _text(project, "src/application/use_cases/orders.py")
    assert 'data["items"]' in _text(project, "tests/test_orders.py")

    ports = _text(project, "src/application/ports/repositories.py")
    assert "from src.domain.entities.order import Order" in ports
    assert "class OrderRepository(Protocol):" in ports
    assert "    orders: OrderRepository" in ports

    assert "self.orders = SqlOrderRepository(session)" in _text(
        project, "src/infra/db/unit_of_work.py"
    )
    deps = _text(project, "src/api/dependencies.py")
    assert (
        "OrderServiceDep = Annotated[OrderService, Depends(get_order_service)]" in deps
    )
    assert "from src.application.use_cases.orders import OrderService" in deps
    assert "get_current_user" not in deps  # 骨架没有登录，生成的模块也不依赖登录

    router = _text(project, "src/api/router.py")
    assert "from src.api.routers import orders\n" in router
    assert "api_router.include_router(orders.router)" in router
    assert router.index("orders.router") < router.index(ANCHOR_ROUTERS)

    models = _text(project, "src/infra/db/models/__init__.py")
    assert "from src.infra.db.models.order import OrderModel  # noqa: F401" in models

    migration = _text(
        project, next(c for c in result.created if c.endswith("_add_orders.py"))
    )
    # 新项目没有任何迁移：第一个模块的迁移是迁移链的起点，也没有 users 表可依赖
    assert "down_revision: str | None = None" in migration
    assert "owner_id" not in migration
    assert "users" not in migration


def test_second_module_chains_migrations_and_sorts_router_imports(
    project: Path,
) -> None:
    first = add_module(project, build_names("orders", None, None), fmt=False)
    second = add_module(project, build_names("customers", None, None), fmt=False)

    assert "from src.api.routers import customers, orders" in _text(
        project, "src/api/router.py"
    )

    orders_file = next(
        project / c for c in first.created if c.endswith("_add_orders.py")
    )
    orders_rev = re.search(
        r'^revision: str = "(\w+)"', orders_file.read_text(encoding="utf-8"), re.M
    )
    assert orders_rev is not None
    customers_file = next(
        project / c for c in second.created if c.endswith("_add_customers.py")
    )
    assert (
        f'down_revision: str | None = "{orders_rev.group(1)}"'
        in customers_file.read_text(encoding="utf-8")
    )


def test_compound_name_is_not_substituted_twice(project: Path) -> None:
    result = add_module(project, build_names("line_items", None, None), fmt=False)
    for rel in result.created:
        content = _text(project, rel)
        assert "line_line" not in content
        assert "LineLine" not in content
    assert "class LineItem:" in _text(project, "src/domain/entities/line_item.py")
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
    assert list((project / "alembic" / "versions").glob("*_add_orders.py"))


def test_cli_add_module_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["add", "--db", "status", "--path", str(tmp_path)]) == 1
    assert "--singular" in capsys.readouterr().err
    assert main(["add", "orders", "--path", str(tmp_path)]) == 1
    assert "不是 fastapi-scaffold" in capsys.readouterr().err
