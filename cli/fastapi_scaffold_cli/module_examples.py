"""业务模块骨架的注释示例。"""

from textwrap import dedent

DB_EXAMPLES = {
    "{pkg}/api/routers/{p}.py": """
        把导入放到文件顶部，路由函数放到 APIRouter 声明之后。
        from {pkg}.api.dependencies import UoWDep
        from {pkg}.api.responses import ApiResponse
        from {pkg}.application.use_cases.{p} import count_{p}

        @router.get("/count", summary="查询数量", description="返回此模块的记录总数。")
        async def get_count(uow: UoWDep) -> ApiResponse[int]:
            return ApiResponse(data=await count_{p}(uow))
    """,
    "{pkg}/application/use_cases/{p}.py": """
        通过工作单元里的仓储查询数量。
        from {pkg}.application.ports.repositories import UnitOfWork

        async def count_{p}(uow: UnitOfWork) -> int:
            return await uow.{p}.count()
    """,
    "{pkg}/application/ports/repositories/{p}.py": """
        声明用例需要的只读仓储方法。
        async def count(self) -> int: ...
    """,
    "{pkg}/infra/repositories/{p}.py": """
        实现 {name}Model 后，用当前会话查询记录总数。
        async def count(self) -> int:
            from sqlalchemy import func, select

            from {pkg}.infra.db.models.{s} import {name}Model

            statement = select(func.count()).select_from({name}Model)
            return await self.session.scalar(statement) or 0
    """,
    "tests/test_{p}.py": """
        用 SQLite 测试夹具写入一条记录，再验证查询结果。
        from fastapi import FastAPI
        from httpx import AsyncClient

        from {pkg}.infra.db.models.{s} import {name}Model

        async def test_count_{p}(app: FastAPI, client: AsyncClient) -> None:
            async with app.state.session_factory() as session:
                session.add({name}Model())
                await session.commit()

            response = await client.get("/api/v1{route_prefix}/count")
            assert response.status_code == 200
            assert response.json()["code"] == "OK"
            assert response.json()["data"] == 1
    """,
}

NO_DB_EXAMPLES = {
    "{pkg}/api/routers/{p}.py": """
        参考适配器示例装配 {name}StatusDep，再把路由函数放到 APIRouter 声明之后。
        from {pkg}.api.dependencies import {name}StatusDep
        from {pkg}.api.responses import ApiResponse
        from {pkg}.application.use_cases.{p} import read_{p}_status

        @router.get("/status", summary="查询服务状态", description="返回上游服务是否可用。")
        async def get_status(reader: {name}StatusDep) -> ApiResponse[bool]:
            return ApiResponse(data=await read_{p}_status(reader))
    """,
    "{pkg}/application/use_cases/{p}.py": """
        通过端口读取上游状态。
        from {pkg}.application.ports.{p} import {name}StatusReader

        async def read_{p}_status(reader: {name}StatusReader) -> bool:
            return await reader.is_available()
    """,
    "{pkg}/application/ports/{p}.py": """
        声明用例依赖的上游状态查询方法。
        from typing import Protocol

        class {name}StatusReader(Protocol):
            async def is_available(self) -> bool: ...
    """,
    "{pkg}/infra/adapters/{p}.py": """
        用注入的 HTTP 客户端查询上游状态。
        from httpx import AsyncClient, RequestError

        from {pkg}.application.errors import IntegrationError

        class Http{name}StatusReader:
            def __init__(self, client: AsyncClient, url: str) -> None:
                self.client = client
                self.url = url

            async def is_available(self) -> bool:
                try:
                    response = await self.client.get(self.url)
                except RequestError as exc:
                    raise IntegrationError("查询上游状态失败") from exc
                return response.is_success

        # 在 api/dependencies.py 装配依赖，并将示例 URL 换成业务配置：
        from {pkg}.application.ports.{p} import {name}StatusReader
        from {pkg}.infra.adapters.{p} import Http{name}StatusReader

        async def get_{s}_status_reader(client: HttpClientDep) -> {name}StatusReader:
            return Http{name}StatusReader(client, "https://example.com/")

        {name}StatusDep = Annotated[{name}StatusReader, Depends(get_{s}_status_reader)]
    """,
    "tests/test_{p}.py": """
        用内存替身验证用例，测试无需连接真实上游。
        from {pkg}.application.use_cases.{p} import read_{p}_status

        class AvailableReader:
            async def is_available(self) -> bool:
                return True

        async def test_read_{p}_status() -> None:
            assert await read_{p}_status(AvailableReader()) is True
    """,
}


def render_example(
    template: str,
    pkg: str,
    plural: str,
    singular: str,
    class_name: str,
    *,
    route_prefix: str,
    indent: str = "",
) -> str:
    """生成一段注释，保留用于复制示例的 Python 缩进。"""
    heading, *code = (
        dedent(template)
        .strip()
        .format(
            pkg=pkg, p=plural, s=singular, name=class_name, route_prefix=route_prefix
        )
        .splitlines()
    )
    lines = [f"{indent}# 示例：{heading}"]
    lines.extend(f"{indent}# {line}" if line else f"{indent}#" for line in code)
    return "\n" + "\n".join(lines) + "\n"
