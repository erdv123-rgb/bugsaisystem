"""Google registration followed by a mandatory Construction System password.

Google verifies identity once; the user then creates a password for this system (never
their Google password). Afterwards they sign in with email (or username) + that password.
"""

import pytest
from conftest import upload
from sqlalchemy import func, select
from test_google_oauth import (  # noqa: F401  (google is a fixture)
    SYSTEM_PASSWORD,
    bearer,
    complete_setup,
    google,
    google_sign_in,
    register,
)

from rag_backend.database.models import User
from rag_backend.database.repositories import UserRepository
from rag_backend.services.auth_service import (
    create_password_setup_token,
    create_session_token,
    verify_password,
)

ADMIN_EMAIL = "delcarmenerica01@gmail.com"


async def password_login(client, identifier: str, password: str = SYSTEM_PASSWORD):
    return await client.post("/api/v1/auth/login", json={"username": identifier, "password": password})


async def get_user(session_factory, username: str) -> User:
    async with session_factory() as session:
        return await UserRepository(session).get_by_username(username)


# 1. Google first-time registration -----------------------------------------------------


async def test_first_google_sign_in_asks_for_a_password_instead_of_a_session(
    client, google, session_factory
) -> None:
    response = await google_sign_in(client, google)
    assert response.status_code == 200
    body = response.json()
    assert body["setup_required"] is True
    assert body["username"] == "juan" and body["email"] == "juan@gmail.com"
    assert body["expires_in"] == 900
    assert "access_token" not in body

    user = await get_user(session_factory, "juan")
    assert user.role == "pending" and user.password_hash is None
    assert user.google_subject_id == "google-sub-juan-001"

    info = await client.post("/api/v1/auth/password-setup/info", json={"setup_token": body["setup_token"]})
    assert info.json() == {"username": "juan", "email": "juan@gmail.com"}


# 2. Mandatory password setup -------------------------------------------------------------


async def test_no_session_before_the_password_is_created(client, google, session_factory) -> None:
    body = (await google_sign_in(client, google)).json()
    # The setup token is not a session token.
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['setup_token']}"})
    assert me.status_code == 401
    # Even a correctly signed session for a password-less account is refused.
    session_token = create_session_token("juan", None, 3600)
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {session_token}"})
    assert me.status_code == 401
    # Password sign-in is impossible until a password exists.
    assert (await password_login(client, "juan@gmail.com", "anything-at-all")).status_code == 401
    # Signing in with Google again still requires the password step.
    again = await google_sign_in(client, google)
    assert again.json()["setup_required"] is True
    assert (await get_user(session_factory, "juan")).password_hash is None


@pytest.mark.parametrize(
    "password,confirmation,extra",
    [
        ("short-pw", "short-pw", {}),                                   # under 10 characters
        ("long-enough-password", "different-password", {}),            # mismatch
        ("long-enough-password", "long-enough-password", {"role": "admin"}),
        ("long-enough-password", "long-enough-password", {"username": "maria"}),
    ],
)
async def test_invalid_password_setup_is_rejected(client, google, session_factory, password, confirmation, extra) -> None:
    body = (await google_sign_in(client, google)).json()
    response = await client.post(
        "/api/v1/auth/password-setup",
        json={"setup_token": body["setup_token"], "password": password, "password_confirmation": confirmation, **extra},
    )
    assert response.status_code == 422
    assert password not in response.text
    user = await get_user(session_factory, "juan")
    assert user.password_hash is None and user.role == "pending"


async def test_setup_token_is_single_use(client, google) -> None:
    setup = await google_sign_in(client, google)
    await complete_setup(client, setup)
    token = setup.json()["setup_token"]
    response = await client.post(
        "/api/v1/auth/password-setup",
        json={"setup_token": token, "password": "attacker-password-1", "password_confirmation": "attacker-password-1"},
    )
    assert response.status_code == 409
    assert response.json()["error_code"] == "password_already_set"
    # The original password still works; the attacker's does not.
    assert (await password_login(client, "juan@gmail.com")).status_code == 200
    assert (await password_login(client, "juan@gmail.com", "attacker-password-1")).status_code == 401


async def test_tampered_expired_or_foreign_setup_tokens_are_rejected(client, google, session_factory) -> None:
    body = (await google_sign_in(client, google)).json()
    token_body, signature = body["setup_token"].split(".")
    from rag_backend.services.auth_service import create_signed_payload

    expired = create_signed_payload({"sub": "juan", "gsub": "google-sub-juan-001"}, "password-setup", -1)
    wrong_google_account = create_password_setup_token("juan", "some-other-google-account")
    session_token = create_session_token("juan", None, 3600)
    for token in (f"{token_body}.{signature[:-2]}AA", expired, wrong_google_account, session_token, "garbage"):
        response = await client.post(
            "/api/v1/auth/password-setup",
            json={"setup_token": token, "password": "long-enough-password", "password_confirmation": "long-enough-password"},
        )
        assert response.status_code == 400, token
        assert response.json()["error_code"] == "setup_expired"
    assert (await get_user(session_factory, "juan")).password_hash is None


async def test_deactivated_account_cannot_finish_setup(client, google, session_factory) -> None:
    body = (await google_sign_in(client, google)).json()
    async with session_factory() as session:
        users = UserRepository(session)
        await users.update_user(await users.get_by_username("juan"), is_active=False)
    response = await client.post(
        "/api/v1/auth/password-setup",
        json={"setup_token": body["setup_token"], "password": "long-enough-password", "password_confirmation": "long-enough-password"},
    )
    assert response.status_code == 403
    assert response.json()["error_code"] == "account_inactive"


# 3. Password hashing ---------------------------------------------------------------------


async def test_password_is_stored_only_as_a_scrypt_hash(client, google, session_factory) -> None:
    await register(client, google)
    user = await get_user(session_factory, "juan")
    assert user.password_hash.startswith("scrypt$")
    assert SYSTEM_PASSWORD not in user.password_hash
    assert verify_password(SYSTEM_PASSWORD, user.password_hash)
    assert not verify_password("wrong-password-123", user.password_hash)
    # Nothing Google-password-like exists anywhere in the user model.
    assert not any("google_password" in column.name or "gmail" in column.name for column in User.__table__.columns)


# 4/5/9. Email + password sign-in, wrong passwords, session creation ----------------------


async def test_email_and_password_login_after_google_registration(client, google) -> None:
    await register(client, google)
    for identifier in ("juan@gmail.com", "  JUAN@Gmail.com ", "juan"):
        response = await password_login(client, identifier)
        assert response.status_code == 200, identifier
        body = response.json()
        assert body["username"] == "juan" and body["role"] == "pending"
        # A normal application session is created.
        me = await client.get("/api/v1/auth/me", headers=bearer(response))
        assert me.status_code == 200 and me.json()["username"] == "juan"


async def test_wrong_password_and_unknown_email_are_rejected(client, google) -> None:
    await register(client, google)
    for identifier, password in (
        ("juan@gmail.com", "not-the-right-password"),
        ("juan@gmail.com", ""),
        ("nobody@gmail.com", SYSTEM_PASSWORD),
    ):
        response = await password_login(client, identifier, password)
        assert response.status_code in (401, 422)
        if response.status_code == 401:
            assert response.json()["detail"] == "Incorrect username or password."


async def test_invalid_email_identifiers_are_rejected(client) -> None:
    for identifier in ("juan@", "@gmail.com", "a b@gmail.com", "x" * 330 + "@gmail.com"):
        response = await password_login(client, identifier, "whatever-password")
        assert response.status_code == 422, identifier


async def test_google_stays_optional_after_password_is_set(client, google) -> None:
    await register(client, google)
    response = await google_sign_in(client, google)
    assert response.status_code == 200
    assert "access_token" in response.json()  # direct session, no setup step


# 6. Existing admin account created with --google-only -----------------------------------


@pytest.mark.parametrize("already_linked", [True, False])
async def test_existing_google_only_admin_sets_password_and_keeps_admin(
    client, google, session_factory, already_linked
) -> None:
    # Same state as the real "erica" account: admin, Google-only (no password).
    async with session_factory() as session:
        await UserRepository(session).create_user(
            "erica",
            None,
            role="admin",
            email=ADMIN_EMAIL,
            google_subject_id="erica-google-sub" if already_linked else None,
        )

    setup = await google_sign_in(client, google, sub="erica-google-sub", email=ADMIN_EMAIL, name="Erica")
    assert setup.json()["setup_required"] is True and setup.json()["username"] == "erica"
    session = await complete_setup(client, setup, "erica-system-password")
    assert session.json()["role"] == "admin"

    erica = await get_user(session_factory, "erica")
    assert erica.role == "admin" and erica.google_subject_id == "erica-google-sub"
    async with session_factory() as db:
        assert (await db.execute(select(func.count()).select_from(User))).scalar_one() == 1

    login = await password_login(client, ADMIN_EMAIL, "erica-system-password")
    assert login.status_code == 200 and login.json()["role"] == "admin"
    assert (await client.get("/api/v1/admin/users", headers=bearer(login))).status_code == 200


# 7/8. Pending behaviour and role preservation --------------------------------------------


async def test_pending_user_after_registration(client, google) -> None:
    session = await register(client, google)
    headers = bearer(session)
    assert (await client.get("/api/v1/auth/me", headers=headers)).json()["role"] == "pending"
    assert (await client.get("/api/v1/documents", headers=headers)).status_code == 403
    assert (await client.get("/api/v1/admin/users", headers=headers)).status_code == 403
    login = await password_login(client, "juan@gmail.com")
    assert (await client.get("/api/v1/documents", headers=bearer(login))).status_code == 403


async def test_role_is_preserved_through_setup_and_later_logins(client, google, session_factory) -> None:
    setup = await google_sign_in(client, google)
    async with session_factory() as session:
        users = UserRepository(session)
        await users.update_user(await users.get_by_username("juan"), role="site_engineer")
    assert (await complete_setup(client, setup)).json()["role"] == "site_engineer"
    assert (await password_login(client, "juan@gmail.com")).json()["role"] == "site_engineer"
    assert (await google_sign_in(client, google)).json()["role"] == "site_engineer"


# 10. Document / user isolation -----------------------------------------------------------


async def test_isolation_between_google_registered_users(client, google, session_factory) -> None:
    await register(client, google)
    await register(client, google, sub="sub-pedro", email="pedro@gmail.com", name="Pedro")
    async with session_factory() as session:
        users = UserRepository(session)
        for name in ("juan", "pedro"):  # a role with a document workspace (contractors have none)
            await users.update_user(await users.get_by_username(name), role="site_engineer")

    juan = bearer(await password_login(client, "juan@gmail.com"))
    pedro = bearer(await password_login(client, "pedro@gmail.com"))
    doc = await upload(client, juan, "juan-boq.txt", b"juan bill of quantities cement 40 bags")
    assert doc.status_code == 200 and doc.json()["user_id"] == "juan"

    assert (await client.get("/api/v1/documents", headers=pedro)).json() == []
    blocked = await client.post(
        "/api/v1/query", headers=pedro, json={"query": "cement", "file_id": doc.json()["file_id"]}
    )
    assert blocked.status_code == 404
    search = await client.post("/api/v1/query", headers=pedro, json={"query": "bill of quantities cement"})
    assert "juan bill of quantities cement 40 bags" not in search.json()["contexts"]
    own = await client.post("/api/v1/query", headers=juan, json={"query": "bill of quantities cement"})
    assert own.json()["contexts"] == ["juan bill of quantities cement 40 bags"]
