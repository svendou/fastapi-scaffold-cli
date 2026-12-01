from httpx import AsyncClient

from tests.conftest import PASSWORD


async def test_register_login_me(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    r = await client.get("/api/v1/auth/me", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == "OK"
    assert body["data"]["username"] == "alice"
    assert "hashed_password" not in body["data"]


async def test_duplicate_register_returns_409(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    r = await client.post(
        "/api/v1/auth/register",
        json={"username": "alice2", "email": "alice@example.com", "password": PASSWORD},
    )
    assert r.status_code == 409
    assert r.json()["code"] == "CONFLICT"


async def test_wrong_password(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "wrong-pass"},
    )
    assert r.status_code == 401
    assert r.json()["code"] == "AUTHENTICATION_FAILED"
    assert r.headers["WWW-Authenticate"] == "Bearer"


async def test_missing_and_invalid_token(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    r = await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401


async def test_refresh_token_flow(client: AsyncClient) -> None:
    await client.post(
        "/api/v1/auth/register",
        json={"username": "bob", "email": "bob@example.com", "password": PASSWORD},
    )
    tokens = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "bob@example.com", "password": PASSWORD},
        )
    ).json()["data"]

    r = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert r.status_code == 200
    assert r.json()["data"]["access_token"]

    # access token 不能当 refresh token 用
    r = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["access_token"]}
    )
    assert r.status_code == 401


async def test_validation_error_format(client: AsyncClient) -> None:
    r = await client.post(
        "/api/v1/auth/register", json={"username": "x", "email": "bad"}
    )
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert isinstance(body["details"], list)
