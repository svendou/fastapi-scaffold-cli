"""接口文档规范：每个接口必须写 summary 和 description，并归属到 tags（见 AGENTS.md 第 6 节）。

新增接口忘记写文档时，这个测试会列出所有不合规的接口。
"""

from fastapi.routing import APIRoute
from src.config.settings import Settings
from src.main import create_app


def test_every_route_is_documented(settings: Settings) -> None:
    app = create_app(settings)
    routes = [r for r in app.routes if isinstance(r, APIRoute)]
    assert routes, "没有找到任何接口，测试本身失效"

    problems: list[str] = []
    for route in routes:
        where = f"{','.join(sorted(route.methods or []))} {route.path}"
        summary = (route.summary or "").strip()
        description = (route.description or "").strip()
        if not summary:
            problems.append(f"{where}: 缺少 summary")
        if not description:
            problems.append(f"{where}: 缺少 description")
        elif description == summary:
            problems.append(f"{where}: description 不能和 summary 一样，请写清规则和错误码")
        if not route.tags:
            problems.append(f"{where}: 缺少 tags（在 APIRouter(tags=[...]) 上声明）")

    assert not problems, "接口文档不合规：\n" + "\n".join(problems)
