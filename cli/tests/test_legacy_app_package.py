"""兼容 0.2.4、0.2.5 生成的项目：顶层包名是 app 而不是 src。"""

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

_IMPORT = re.compile(r"^(\s*)(from|import) src\.", re.M)


@pytest.fixture
def app_project(tmp_path: Path) -> Path:
    """用当前模板生成项目，再改造成 0.2.4 / 0.2.5 的结构：src/ → app/，导入 src. → app."""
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
    shutil.move(target / "src", target / "app")
    for path in target.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        path.write_text(_IMPORT.sub(r"\1\2 app.", text), encoding="utf-8")
    return target


def _snapshot(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


def test_detect_package(app_project: Path, tmp_path: Path) -> None:
    assert detect_package(app_project) == "app"
    with pytest.raises(GenerateError, match=r"src/main.py"):
        detect_package(tmp_path)


def test_add_into_app_project_uses_src(app_project: Path) -> None:
    result = add_module(app_project, build_names("orders", None, "订单"), fmt=False)
    assert "app/api/routers/orders.py" in result.created
    assert not (app_project / "src").exists()

    for rel in result.created:
        if rel.endswith(".py") and not rel.startswith("alembic/"):
            content = (app_project / rel).read_text(encoding="utf-8")
            assert not re.search(r"^\s*(from|import) src\.", content, re.M), rel

    router = (app_project / "app/api/router.py").read_text(encoding="utf-8")
    assert "from app.api.routers import auth, items, orders" in router
    deps = (app_project / "app/api/dependencies.py").read_text(encoding="utf-8")
    assert "from app.application.use_cases.orders import OrderService" in deps
    # 新导入与已有的 app. 导入排在一起，而不是另起一组
    lines = deps.splitlines()
    idx = lines.index("from app.application.use_cases.orders import OrderService")
    assert lines[idx - 1].startswith("from app.")


def test_add_then_remove_restores_app_project(app_project: Path) -> None:
    before = _snapshot(app_project)
    add_module(app_project, build_names("orders", None, None), fmt=False)
    apply_removal(plan_removal(app_project, "orders", purge_migration=True), fmt=False)
    assert _snapshot(app_project) == before
