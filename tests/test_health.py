from httpx import AsyncClient


async def test_live(client: AsyncClient) -> None:
    r = await client.get("/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "alive"}


async def test_ready_checks_dependencies(client: AsyncClient) -> None:
    r = await client.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["checks"] == {"database": True, "cache": True}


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
