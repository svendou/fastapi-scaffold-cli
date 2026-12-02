"""Runnable HTTP module templates and dependency registration."""

from textwrap import dedent

EXAMPLE_UPSTREAM_URL = "https://example.com/"

HTTP_FILES = {
    "{pkg}/application/dto/{p}.py": """
        from pydantic import BaseModel, Field


        class {name}Status(BaseModel):
            available: bool = Field(description="上游服务是否可用")
    """,
    "{pkg}/application/ports/{p}.py": """
        from typing import Protocol


        class {name}Reader(Protocol):
            async def is_available(self) -> bool: ...
    """,
    "{pkg}/application/use_cases/{p}.py": """
        from {pkg}.application.dto.{p} import {name}Status
        from {pkg}.application.ports.{p} import {name}Reader


        async def read_{p}_status(reader: {name}Reader) -> {name}Status:
            return {name}Status(available=await reader.is_available())
    """,
    "{pkg}/infra/adapters/{p}.py": """
        import httpx

        from {pkg}.application.errors import IntegrationError


        class Http{name}Reader:
            def __init__(self, client: httpx.AsyncClient, url: str) -> None:
                self.client = client
                self.url = url

            async def is_available(self) -> bool:
                try:
                    response = await self.client.get(self.url)
                    response.raise_for_status()
                except httpx.HTTPError as exc:
                    raise IntegrationError("查询上游状态失败") from exc
                return True
    """,
    "{pkg}/api/routers/{p}.py": """
        from fastapi import APIRouter

        from {pkg}.api.dependencies import {name}StatusDep
        from {pkg}.api.responses import ApiResponse, ErrorResponse
        from {pkg}.application.dto.{p} import {name}Status
        from {pkg}.application.use_cases.{p} import read_{p}_status

        # [scaffold:module:http:{s}]
        router = APIRouter(prefix={prefix}, tags=[{tag}])


        @router.get(
            "/status",
            summary="查询服务状态",
            description="查询上游服务的可用状态。上游请求失败时返回 502。",
            responses={{502: {{"model": ErrorResponse, "description": "上游服务请求失败"}}}},
        )
        async def get_status(reader: {name}StatusDep) -> ApiResponse[{name}Status]:
            return ApiResponse(data=await read_{p}_status(reader))
    """,
    "tests/test_{p}.py": """
        import httpx
        import pytest
        from fastapi import FastAPI

        from {pkg}.api.dependencies import get_http_client


        @pytest.mark.parametrize(("upstream", "expected", "code"), [(200, 200, "OK"), (503, 502, "INTEGRATION_ERROR")])
        async def test_{p}_status(app: FastAPI, client: httpx.AsyncClient, upstream: int, expected: int, code: str) -> None:
            transport = httpx.MockTransport(lambda request: httpx.Response(upstream))
            async with httpx.AsyncClient(transport=transport) as mock_client:
                app.dependency_overrides[get_http_client] = lambda: mock_client
                try:
                    response = await client.get("/api/v1{route}/status")
                finally:
                    del app.dependency_overrides[get_http_client]
            assert response.status_code == expected
            assert response.json()["code"] == code
            if expected == 200:
                assert response.json()["data"]["available"] is True


        def test_{p}_openapi_error_response(app: FastAPI) -> None:
            operation = app.openapi()["paths"]["/api/v1{route}/status"]["get"]
            schema = operation["responses"]["502"]["content"]["application/json"]["schema"]
            assert schema["$ref"] == "#/components/schemas/ErrorResponse"
    """,
}


def dependency_block(module: str, name: str) -> str:
    return dedent(f"""
        # [scaffold:dependency:{module}]
        async def get_{module}_reader(client: HttpClientDep) -> {name}Reader:
            return Http{name}Reader(client, "{EXAMPLE_UPSTREAM_URL}")


        {name}StatusDep = Annotated[{name}Reader, Depends(get_{module}_reader)]
        # [/scaffold:dependency:{module}]
    """).strip()
