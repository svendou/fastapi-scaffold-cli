"""兼容 0.2.3 及更早版本生成的项目：顶层包名是 src 而不是 app。"""

import hashlib
import re
import shutil
from pathlib import Path

import pytest
from fastapi_scaffold_cli.generator import GenerateError, ProjectOptions, generate
from fastapi_scaffold_cli.module_generator import (
    add_module,
    build_names,
    detect_package,
)
from fastapi_scaffold_cli.module_remover import apply_removal, plan_removal

_IMPORT = re.compile(r"^(\s*)(from|import) app\.", re.M)


@pytest.fixture
def legacy_project(tmp_path: Path) -> Path:
    """用当前模板生成项目，再改造成旧版结构：app/ → src/，导入 app. → src."""
    target = tmp_path / "old-api"
    generate(
        ProjectOptions(
            target=target,
            name="old-api",
            title="Old",
            port=18089,
            git=False,
            lock=False,
        )
    )
    shutil.move(target / "app", target / "src")
    for path in target.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        path.write_text(_IMPORT.sub(r"\1\2 src.", text), encoding="utf-8")
    return target


def _snapshot(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


def test_detect_package(legacy_project: Path, tmp_path: Path) -> None:
    assert detect_package(legacy_project) == "src"
    with pytest.raises(GenerateError, match=r"app/main.py"):
        detect_package(tmp_path)


def test_add_into_legacy_project_uses_src(legacy_project: Path) -> None:
    result = add_module(legacy_project, build_names("orders", None, "订单"), fmt=False)
    assert "src/api/routers/orders.py" in result.created
    assert not (legacy_project / "app").exists()

    for rel in result.created:
        if rel.endswith(".py") and not rel.startswith("alembic/"):
            content = (legacy_project / rel).read_text(encoding="utf-8")
            assert not re.search(r"^\s*(from|import) app\.", content, re.M), rel

    router = (legacy_project / "src/api/router.py").read_text(encoding="utf-8")
    assert "from src.api.routers import auth, items, orders" in router
    deps = (legacy_project / "src/api/dependencies.py").read_text(encoding="utf-8")
    assert "from src.application.use_cases.orders import OrderService" in deps
    # 新导入与已有的 src. 导入排在一起，而不是另起一组
    lines = deps.splitlines()
    idx = lines.index("from src.application.use_cases.orders import OrderService")
    assert lines[idx - 1].startswith("from src.")


def test_add_then_remove_restores_legacy_project(legacy_project: Path) -> None:
    before = _snapshot(legacy_project)
    add_module(legacy_project, build_names("orders", None, None), fmt=False)
    apply_removal(
        plan_removal(legacy_project, "orders", purge_migration=True), fmt=False
    )
    assert _snapshot(legacy_project) == before
