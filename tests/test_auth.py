"""Authentication: who is signed in, and rejection of unauthenticated requests."""

from conftest import login, upload

from rag_backend.database.repositories import UserRepository
from rag_backend.services.auth_service import (
    create_session_token,
    hash_password,
    read_session_token,
)


async def test_login_with_correct_password_returns_session(client, users) -> None:
    response = await client.post(
        "/api/v1/auth/login", json={"username": "alice", "password": users["alice"]}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["username"] == "alice"
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 3600
    assert read_session_token(body["access_token"]).username == "alice"


async def test_username_is_case_insensitive(client, users) -> None:
    response = await client.post(
        "/api/v1/auth/login", json={"username": "  Alice ", "password": users["alice"]}
    )
    assert response.status_code == 200
    assert response.json()["username"] == "alice"


async def test_wrong_password_is_rejected(client, users) -> None:
    response = await client.post(
        "/api/v1/auth/login", json={"username": "alice", "password": "not-her-password"}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect username or password."


async def test_unknown_user_gets_the_same_error(client, users) -> None:
    response = await client.post(
        "/api/v1/auth/login", json={"username": "mallory", "password": "whatever-123"}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect username or password."


async def test_deactivated_user_cannot_sign_in_or_use_old_session(
    client, users, session_factory
) -> None:
    headers = await login(client, "alice")
    async with session_factory() as session:
        repository = UserRepository(session)
        await repository.update_user(await repository.get_by_username("alice"), is_active=False)

    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401
    response = await client.post(
        "/api/v1/auth/login", json={"username": "alice", "password": users["alice"]}
    )
    assert response.status_code == 401


async def test_password_change_signs_out_existing_sessions(client, users, session_factory) -> None:
    headers = await login(client, "alice")
    async with session_factory() as session:
        repository = UserRepository(session)
        user = await repository.get_by_username("alice")
        await repository.update_user(user, password_hash=hash_password("a-brand-new-password"))

    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401
    await login(client, "alice", "a-brand-new-password")


async def test_authenticated_request_is_accepted(client, users) -> None:
    headers = await login(client, "alice")
    response = await client.get("/api/v1/auth/me", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"username": "alice", "role": "site_engineer", "name": None}


async def test_unauthenticated_requests_are_rejected(client, users) -> None:
    for method, path, kwargs in (
        ("GET", "/api/v1/auth/me", {}),
        ("GET", "/api/v1/documents", {}),
        ("POST", "/api/v1/query", {"json": {"query": "anything"}}),
        ("POST", "/api/v1/documents/ingest", {"files": {"file": ("a.txt", b"hello")}}),
    ):
        response = await client.request(method, path, **kwargs)
        assert response.status_code == 401, path
        assert response.json()["detail"] == "Please sign in to continue."


async def test_tampered_token_is_rejected(client, users) -> None:
    headers = await login(client, "alice")
    body, signature = headers["Authorization"].removeprefix("Bearer ").split(".")
    # Re-use alice's signature on a payload that claims to be bob.
    forged_body = create_session_token("bob", "x", 3600).split(".")[0]
    for token in (f"{forged_body}.{signature}", f"{body}.{signature[:-2]}xx", "garbage"):
        response = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401


async def test_expired_token_is_rejected(client, users, session_factory) -> None:
    async with session_factory() as session:
        alice = await UserRepository(session).get_by_username("alice")
    expired = create_session_token("alice", alice.password_hash, ttl_seconds=-1)
    response = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert response.status_code == 401


async def test_signed_token_for_unknown_user_is_rejected(client, users) -> None:
    token = create_session_token("ghost", hash_password("x"), 3600)
    response = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_invalid_usernames_are_rejected_with_422(client, users) -> None:
    for username in ("", "   ", "a" * 65, "bad name", "../alice", "alice;drop"):
        response = await client.post(
            "/api/v1/auth/login", json={"username": username, "password": "some-password"}
        )
        assert response.status_code == 422, username
        assert "Usernames must be" in response.json()["detail"][0]["msg"]


async def test_upload_requires_login_even_with_user_id_field(client, users) -> None:
    response = await upload(client, {}, "a.txt", b"hello", data={"user_id": "alice"})
    assert response.status_code == 401
