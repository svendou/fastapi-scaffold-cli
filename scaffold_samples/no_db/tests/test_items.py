"""物品接口测试，使用模拟上游。"""

import httpx
import pytest
from fastapi import FastAPI

from src.api.dependencies import get_item_service
from src.application.use_cases.items import ItemService
from src.config.settings import AppSettings, DatabaseSettings, RedisSettings, Settings
from src.infra.adapters.items import HttpItemReader
from src.main import create_app


@pytest.fixture
def items_app() -> FastAPI:
    return create_app(
        Settings(
            _env_file=None,
            app=AppSettings(env="test"),
            database=DatabaseSettings(enabled=False),
            redis=RedisSettings(enabled=False),
        )
    )


async def test_items_requires_configuration(items_app: FastAPI) -> None:
    async with (
        items_app.router.lifespan_context(items_app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=items_app), base_url="http://test"
        ) as client,
    ):
        invalid = await client.get("/api/v1/items")
        assert invalid.status_code == 422
        assert invalid.json()["code"] == "VALIDATION_ERROR"

        response = await client.get("/api/v1/items", params={"keyword": "example"})
        assert response.status_code == 503
        assert response.json()["code"] == "FEATURE_DISABLED"


@pytest.mark.parametrize(
    ("upstream_status", "expected_status", "expected_code"),
    [(200, 200, "OK"), (500, 502, "INTEGRATION_ERROR")],
)
async def test_items_upstream_response(
    items_app: FastAPI, upstream_status: int, expected_status: int, expected_code: str
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.params["keyword"] == "example"
        return httpx.Response(upstream_status, json={"name": "Example"})

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(respond)) as upstream,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=items_app), base_url="http://test"
        ) as client,
    ):
        items_app.dependency_overrides[get_item_service] = lambda: ItemService(
            HttpItemReader(upstream, url="https://example.test/search")
        )
        response = await client.get("/api/v1/items", params={"keyword": "example"})

    assert response.status_code == expected_status
    assert response.json()["code"] == expected_code
