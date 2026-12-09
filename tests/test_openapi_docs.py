"""接口文档规范：每个接口必须写 summary 和 description，并归属到 tags（见 AGENTS.md 第 4.3 节）。

新增接口忘记写文档时，这个测试会列出所有不合规的接口。
"""

from collections.abc import Iterator

from fastapi.routing import APIRoute

from src.api.app import create_app
from src.config.settings import Settings


def iter_api_routes(routes) -> Iterator[APIRoute]:
    """递归取出所有接口。

    旧版本 FastAPI 的 include_router 会把接口展平到 app.routes；
    新版本（0.165+）把被包含的路由器包成对象，接口在 original_router.routes 里。
    """
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
            continue
        nested = getattr(getattr(route, "original_router", None), "routes", None)
        if nested is None:
            nested = getattr(route, "routes", None)
        if nested:
            yield from iter_api_routes(nested)


def test_every_route_is_documented(settings: Settings) -> None:
    app = create_app(settings)
    routes = [r for r in iter_api_routes(app.routes) if r.include_in_schema]

    # 自检：找到的接口数必须和 OpenAPI 文档一致，防止 FastAPI 改了路由结构后测试悄悄漏检
    documented = sum(len(methods) for methods in app.openapi()["paths"].values())
    found = sum(len(route.methods or ()) for route in routes)
    assert routes, "没有找到任何接口，测试本身失效"
    assert found == documented, (
        f"遍历到 {found} 个接口，但 OpenAPI 文档里有 {documented} 个，路由遍历逻辑需要更新"
    )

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
            problems.append(
                f"{where}: description 不能和 summary 一样，请写清规则和错误码"
            )
        if not route.tags:
            problems.append(f"{where}: 缺少 tags（在 APIRouter(tags=[...]) 上声明）")

    assert not problems, "接口文档不合规：\n" + "\n".join(problems)
