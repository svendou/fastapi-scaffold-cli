from httpx import AsyncClient

from tests.conftest import register_and_login


async def test_item_crud(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    r = await client.post(
        "/api/v1/items",
        json={"name": "键盘", "description": "机械"},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    item_id = r.json()["data"]["id"]

    r = await client.get(f"/api/v1/items/{item_id}", headers=auth_headers)
    assert r.json()["data"]["name"] == "键盘"

    r = await client.patch(
        f"/api/v1/items/{item_id}", json={"name": "鼠标"}, headers=auth_headers
    )
    assert r.status_code == 200
    assert r.json()["data"]["name"] == "鼠标"

    # 更新后缓存已失效，读到的是新值
    r = await client.get(f"/api/v1/items/{item_id}", headers=auth_headers)
    assert r.json()["data"]["name"] == "鼠标"

    r = await client.delete(f"/api/v1/items/{item_id}", headers=auth_headers)
    assert r.status_code == 204

    r = await client.get(f"/api/v1/items/{item_id}", headers=auth_headers)
    assert r.status_code == 404


async def test_pagination(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    for i in range(3):
        await client.post(
            "/api/v1/items", json={"name": f"item-{i}"}, headers=auth_headers
        )

    r = await client.get(
        "/api/v1/items", params={"page": 1, "page_size": 2}, headers=auth_headers
    )
    data = r.json()["data"]
    assert data["total"] == 3
    assert len(data["items"]) == 2

    r = await client.get(
        "/api/v1/items", params={"page_size": 1000}, headers=auth_headers
    )
    assert r.status_code == 422


async def test_cannot_access_others_item(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    r = await client.post("/api/v1/items", json={"name": "私有"}, headers=auth_headers)
    item_id = r.json()["data"]["id"]

    other = await register_and_login(client, "mallory")
    assert (
        await client.get(f"/api/v1/items/{item_id}", headers=other)
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/items/{item_id}", headers=other)
    ).status_code == 404


async def test_items_require_auth(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/items")).status_code == 401
