from httpx import AsyncClient


async def test_item_crud(client: AsyncClient) -> None:
    r = await client.post("/api/v1/items", json={"name": "键盘", "description": "机械"})
    assert r.status_code == 201, r.text
    item_id = r.json()["data"]["id"]

    r = await client.get(f"/api/v1/items/{item_id}")
    assert r.json()["data"]["name"] == "键盘"

    r = await client.patch(f"/api/v1/items/{item_id}", json={"name": "鼠标"})
    assert r.status_code == 200
    assert r.json()["data"]["name"] == "鼠标"

    # 再次读取，拿到的是更新后的值
    r = await client.get(f"/api/v1/items/{item_id}")
    assert r.json()["data"]["name"] == "鼠标"

    r = await client.delete(f"/api/v1/items/{item_id}")
    assert r.status_code == 204

    r = await client.get(f"/api/v1/items/{item_id}")
    assert r.status_code == 404


async def test_pagination(client: AsyncClient) -> None:
    for i in range(3):
        await client.post("/api/v1/items", json={"name": f"item-{i}"})

    r = await client.get("/api/v1/items", params={"page": 1, "page_size": 2})
    data = r.json()["data"]
    assert data["total"] == 3
    assert len(data["items"]) == 2

    r = await client.get("/api/v1/items", params={"page_size": 1000})
    assert r.status_code == 422


async def test_validation_and_missing(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/items", json={"name": ""})).status_code == 422
    assert (await client.get("/api/v1/items/not-exists")).status_code == 404
