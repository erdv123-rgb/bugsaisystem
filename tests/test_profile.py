"""The signed-in user's own profile: read it, change the display name, change the password."""

from conftest import audit_log, login

from rag_backend.config.settings import get_settings
from rag_backend.database.repositories import UserRepository


async def test_profile_shows_the_signed_in_account(client, users, session_factory) -> None:
    async with session_factory() as session:
        repository = UserRepository(session)
        alice = await repository.get_by_username("alice")
        await repository.update_user(alice, email="alice@example.com", google_subject_id="google-123")
    first = await login(client, "alice")
    second = await login(client, "alice")

    response = await client.get("/api/v1/auth/profile", headers=second)
    assert response.status_code == 200
    body = response.json()
    assert body["username"] == "alice"
    assert body["email"] == "alice@example.com"
    assert body["role"] == "site_engineer"
    assert body["has_password"] is True
    assert body["google_linked"] is True
    assert body["created_at"]
    # The previous sign-in (the first session), not this one.
    assert body["last_login_at"]
    assert set(body) == {"username", "name", "email", "role", "has_password", "google_linked", "created_at", "last_login_at"}
    assert (await client.get("/api/v1/auth/profile", headers=first)).status_code == 200


async def test_first_sign_in_has_no_previous_login(client, users) -> None:
    headers = await login(client, "bob")
    body = (await client.get("/api/v1/auth/profile", headers=headers)).json()
    assert body["last_login_at"] is None
    assert body["google_linked"] is False


async def test_profile_requires_sign_in(client, users) -> None:
    assert (await client.get("/api/v1/auth/profile")).status_code == 401
    assert (await client.patch("/api/v1/auth/profile", json={"name": "X"})).status_code == 401
    response = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "a", "new_password": "b" * 10, "new_password_confirmation": "b" * 10},
    )
    assert response.status_code == 401


async def test_display_name_can_be_changed_and_is_cleaned(client, users, session_factory) -> None:
    headers = await login(client, "alice")
    response = await client.patch("/api/v1/auth/profile", json={"name": "  Alice   Santos "}, headers=headers)
    assert response.status_code == 200
    assert response.json()["name"] == "Alice Santos"
    assert (await client.get("/api/v1/auth/me", headers=headers)).json()["name"] == "Alice Santos"
    assert await audit_log(session_factory, "profile_updated") == [("profile_updated", "alice", "alice", {"field": "name"})]


async def test_only_the_name_can_be_changed(client, users) -> None:
    headers = await login(client, "alice")
    for body in ({"name": "A", "role": "manager"}, {"name": "A", "username": "eve"}, {"name": "A", "email": "e@x.com"}, {"role": "manager"}):
        response = await client.patch("/api/v1/auth/profile", json=body, headers=headers)
        assert response.status_code == 422, body
    assert (await client.get("/api/v1/auth/me", headers=headers)).json()["role"] == "site_engineer"


async def test_invalid_names_are_refused(client, users) -> None:
    headers = await login(client, "alice")
    for name in ("", "   ", "x" * 101, "bad\u0000name", "tab\tname\nnew"):
        response = await client.patch("/api/v1/auth/profile", json={"name": name}, headers=headers)
        # Tabs and newlines are whitespace, so they become single spaces and are accepted.
        if name == "tab\tname\nnew":
            assert response.status_code == 200
            assert response.json()["name"] == "tab name new"
        else:
            assert response.status_code == 422, repr(name)


async def test_change_password_keeps_this_browser_signed_in_and_ends_other_sessions(client, users, session_factory) -> None:
    other_device = await login(client, "alice")
    this_device = await login(client, "alice")
    response = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": users["alice"], "new_password": "a-brand-new-password", "new_password_confirmation": "a-brand-new-password"},
        headers=this_device,
    )
    assert response.status_code == 200, response.text
    new_headers = {"Authorization": f"Bearer {response.json()['access_token']}"}

    assert (await client.get("/api/v1/auth/me", headers=new_headers)).status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=this_device)).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=other_device)).status_code == 401
    # The old password no longer works; the new one does.
    old = await client.post("/api/v1/auth/login", json={"username": "alice", "password": users["alice"]})
    assert old.status_code == 401
    await login(client, "alice", "a-brand-new-password")

    entries = await audit_log(session_factory, "password_changed")
    assert entries == [("password_changed", "alice", "alice", {"sessions_ended": 2})]


async def test_wrong_current_password_is_refused_and_counted(client, users, session_factory) -> None:
    headers = await login(client, "alice")
    response = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "not-her-password", "new_password": "a-brand-new-password", "new_password_confirmation": "a-brand-new-password"},
        headers=headers,
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "The current password is incorrect."
    # Still signed in, password unchanged.
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200
    await login(client, "alice")
    failed = await audit_log(session_factory, "login_failed")
    assert failed == [("login_failed", "alice", "alice", {"method": "password_change", "reason": "wrong_password"})]


async def test_repeated_wrong_current_passwords_lock_the_account(client, users, session_factory, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "lockout_max_attempts", 2)
    headers = await login(client, "alice")
    wrong = {"current_password": "nope-nope-nope", "new_password": "a-brand-new-password", "new_password_confirmation": "a-brand-new-password"}
    assert (await client.post("/api/v1/auth/change-password", json=wrong, headers=headers)).status_code == 400
    assert (await client.post("/api/v1/auth/change-password", json=wrong, headers=headers)).status_code == 423
    # Locked: even the right current password is refused for now.
    right = {**wrong, "current_password": users["alice"]}
    assert (await client.post("/api/v1/auth/change-password", json=right, headers=headers)).status_code == 423
    assert [entry[0] for entry in await audit_log(session_factory, "account_locked")] == ["account_locked"]


async def test_new_password_rules(client, users) -> None:
    headers = await login(client, "alice")
    current = users["alice"]
    cases = [
        {"current_password": current, "new_password": "short", "new_password_confirmation": "short"},  # under 10
        {"current_password": current, "new_password": "x" * 257, "new_password_confirmation": "x" * 257},  # over 256
        {"current_password": current, "new_password": "a-brand-new-password", "new_password_confirmation": "something-else-1"},
        {"current_password": current, "new_password": current, "new_password_confirmation": current},  # unchanged
        {"current_password": current, "new_password": "a-brand-new-password"},  # no confirmation
    ]
    for body in cases:
        response = await client.post("/api/v1/auth/change-password", json=body, headers=headers)
        assert response.status_code == 422, body
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200
