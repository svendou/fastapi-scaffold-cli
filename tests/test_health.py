from fastapi import FastAPI
from httpx import AsyncClient

from src.config.logging import request_id_ctx


async def test_live(client: AsyncClient) -> None:
    r = await client.get("/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "alive"}


async def test_ready_checks_dependencies(client: AsyncClient) -> None:
    r = await client.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["checks"] == {"database": True}


async def test_request_id_is_echoed_and_generated(client: AsyncClient) -> None:
    r = await client.get("/health/live", headers={"X-Request-ID": "trace-123"})
    assert r.headers["X-Request-ID"] == "trace-123"

    # 非法 ID（可能用于日志注入）会被替换
    r = await client.get("/health/live", headers={"X-Request-ID": "bad id\nx"})
    assert r.headers["X-Request-ID"] != "bad id\nx"
    assert len(r.headers["X-Request-ID"]) == 32


async def test_unknown_route_uses_unified_error(client: AsyncClient) -> None:
    r = await client.get("/not-exists")
    assert r.status_code == 404
    body = r.json()
    assert body["code"] == "HTTP_404"
    assert body["request_id"] == r.headers["X-Request-ID"]


async def test_unhandled_error_keeps_cors_and_request_id(
    app: FastAPI, client: AsyncClient
) -> None:
    @app.get("/_broken")
    async def broken() -> None:
        raise RuntimeError("unexpected application error")

    token = request_id_ctx.set("outer")
    try:
        response = await client.get(
            "/_broken",
            headers={"Origin": "https://frontend.example", "X-Request-ID": "trace-500"},
        )
        assert response.status_code == 500
        assert response.headers["Access-Control-Allow-Origin"] == "*"
        assert response.headers["Access-Control-Expose-Headers"] == "X-Request-ID"
        assert response.headers["X-Request-ID"] == "trace-500"
        assert "X-Process-Time-Ms" in response.headers
        assert response.json() == {
            "code": "INTERNAL_ERROR",
            "message": "服务器内部错误",
            "request_id": "trace-500",
            "details": None,
        }
        assert request_id_ctx.get() == "outer"
    finally:
        request_id_ctx.reset(token)
