"""Sign in with Google: flow, validation, account creation/linking and session integration.

Google's token endpoint is replaced by FakeGoogle, which returns an ID token built from
claims chosen by each test. Everything else (state/transaction checks, PKCE, ID token
claim validation, account matching, sessions) runs for real.
"""

import base64
import json
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import login, upload
from sqlalchemy import func, select

import rag_backend.main as main
from rag_backend.api import routes
from rag_backend.config.settings import get_settings
from rag_backend.database.models import User
from rag_backend.database.repositories import UserRepository
from rag_backend.services.auth_service import create_session_token, create_signed_payload
from rag_backend.services.google_oauth_service import (
    GOOGLE_SCOPES,
    GoogleSignInError,
    pkce_challenge,
)

CLIENT_ID = "test-client-id.apps.googleusercontent.com"


def make_id_token(claims: dict) -> str:
    def part(data: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'RS256', 'kid': 'test'})}.{part(claims)}.fake-signature"


class FakeGoogle:
    """Stands in for Google's token endpoint."""

    def __init__(self) -> None:
        self.claims: dict = {}
        self.error: GoogleSignInError | None = None
        self.calls: list[dict] = []

    async def exchange_code(self, **kwargs) -> dict:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return {"id_token": make_id_token(self.claims), "access_token": "not-stored"}


@pytest.fixture
def google(client):
    fake = FakeGoogle()
    main.app.dependency_overrides[routes.get_google_token_client] = lambda: fake
    return fake


def claims_for(expected_nonce: str, **overrides) -> dict:
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "google-sub-juan-001",
        "email": "juan@gmail.com",
        "email_verified": True,
        "name": "Juan Dela Cruz",
        "nonce": expected_nonce,
        "iat": int(time.time()),
        "exp": int(time.time()) + 3600,
    }
    claims.update(overrides)
    return {k: v for k, v in claims.items() if v is not None}


async def start(client) -> tuple[dict, dict]:
    response = await client.post("/api/v1/auth/google/start")
    assert response.status_code == 200, response.text
    data = response.json()
    params = {k: v[0] for k, v in parse_qs(urlsplit(data["authorization_url"]).query).items()}
    return data, params


async def google_sign_in(client, google, **claim_overrides):
    data, params = await start(client)
    google.claims = claims_for(params["nonce"], **claim_overrides)
    return await client.post(
        "/api/v1/auth/google/callback",
        json={"code": "one-time-code", "state": params["state"], "transaction": data["transaction"]},
    )


def bearer(response) -> dict:
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


SYSTEM_PASSWORD = "construction-system-pw-1"


async def complete_setup(client, setup_response, password: str = SYSTEM_PASSWORD):
    """Create the system password after Google verification; returns the session response."""
    body = setup_response.json()
    assert body["setup_required"] is True, body
    response = await client.post(
        "/api/v1/auth/password-setup",
        json={"setup_token": body["setup_token"], "password": password, "password_confirmation": password},
    )
    assert response.status_code == 200, response.text
    return response


async def register(client, google, **claim_overrides):
    """First Google sign-in + mandatory password setup = a signed-in session."""
    return await complete_setup(client, await google_sign_in(client, google, **claim_overrides))


async def count_users(session_factory) -> int:
    async with session_factory() as session:
        return (await session.execute(select(func.count()).select_from(User))).scalar_one()


async def get_user(session_factory, username: str) -> User:
    async with session_factory() as session:
        return await UserRepository(session).get_by_username(username)


# --- Authorization request ------------------------------------------------------------


async def test_start_builds_minimal_openid_request(client, google) -> None:
    data, params = await start(client)
    url = urlsplit(data["authorization_url"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://accounts.google.com/o/oauth2/v2/auth"
    assert params["client_id"] == CLIENT_ID
    assert params["redirect_uri"] == "http://localhost:3000/api/auth/google/callback"
    assert params["response_type"] == "code"
    assert params["scope"] == GOOGLE_SCOPES == "openid email profile"
    assert "gmail" not in data["authorization_url"].lower()
    assert params["code_challenge_method"] == "S256"
    assert len(params["state"]) >= 32 and len(params["nonce"]) >= 32
    assert "test-google-client-secret" not in json.dumps(data)


async def test_providers_endpoint_reports_google(client) -> None:
    response = await client.get("/api/v1/auth/providers")
    assert response.json() == {"password": True, "google": True}


async def test_google_not_configured(client, google, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "google_client_secret", None)
    assert (await client.get("/api/v1/auth/providers")).json()["google"] is False

    response = await client.post("/api/v1/auth/google/start")
    assert response.status_code == 503
    assert response.json()["error_code"] == "google_not_configured"

    response = await client.post(
        "/api/v1/auth/google/callback", json={"code": "c", "state": "s", "transaction": "t"}
    )
    assert response.json()["error_code"] == "google_not_configured"


# --- First sign-in, repeat sign-in, linking -------------------------------------------


async def test_first_time_google_user_is_created_pending(client, google, session_factory) -> None:
    response = await google_sign_in(client, google)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["setup_required"] is True
    assert body["username"] == "juan"
    assert "access_token" not in body  # no session until a password is created

    user = await get_user(session_factory, "juan")
    assert user.google_subject_id == "google-sub-juan-001"
    assert user.email == "juan@gmail.com"
    assert user.name == "Juan Dela Cruz"
    assert user.password_hash is None
    assert user.role == "pending"

    # PKCE: the verifier sent to Google matches the challenge in the authorization URL.
    call = google.calls[0]
    assert call["client_secret"] == "test-google-client-secret"
    assert call["redirect_uri"] == "http://localhost:3000/api/auth/google/callback"


async def test_new_google_user_never_becomes_admin(client, google) -> None:
    response = await register(client, google, sub="sub-maria", email="admin@gmail.com", name="admin")
    assert response.json()["role"] == "pending"
    me = await client.get("/api/v1/auth/me", headers=bearer(response))
    assert me.json()["role"] == "pending"
    admin = await client.get("/api/v1/admin/users", headers=bearer(response))
    assert admin.status_code == 403


async def test_pkce_verifier_matches_challenge(client, google) -> None:
    data, params = await start(client)
    google.claims = claims_for(params["nonce"])
    await client.post(
        "/api/v1/auth/google/callback",
        json={"code": "c", "state": params["state"], "transaction": data["transaction"]},
    )
    assert pkce_challenge(google.calls[0]["code_verifier"]) == params["code_challenge"]


async def test_repeat_google_sign_in_does_not_duplicate(client, google, session_factory) -> None:
    first = await google_sign_in(client, google)
    second = await google_sign_in(client, google, name="Juan D. Cruz", email="juan.new@gmail.com")
    assert first.json()["username"] == second.json()["username"] == "juan"
    assert await count_users(session_factory) == 1
    user = await get_user(session_factory, "juan")
    assert user.name == "Juan D. Cruz"  # profile details refreshed
    assert user.email == "juan.new@gmail.com"


async def test_existing_role_is_preserved_on_google_sign_in(client, google, session_factory) -> None:
    await register(client, google)
    async with session_factory() as session:
        repository = UserRepository(session)
        await repository.update_user(await repository.get_by_username("juan"), role="site_engineer")

    response = await google_sign_in(client, google)
    assert response.json()["role"] == "site_engineer"
    assert (await get_user(session_factory, "juan")).role == "site_engineer"


async def test_preprovisioned_email_links_and_keeps_role(client, google, session_factory, users) -> None:
    # An administrator created "maria" with her Google email and the admin role.
    async with session_factory() as session:
        await UserRepository(session).create_user(
            "maria", None, role="admin", email="Maria@Gmail.com"
        )

    response = await google_sign_in(client, google, sub="sub-maria", email="maria@gmail.com", name="Maria")
    assert response.status_code == 200
    assert response.json()["username"] == "maria"  # linked, then asked to create a password
    response = await complete_setup(client, response)
    assert response.json()["username"] == "maria"
    assert response.json()["role"] == "admin"
    maria = await get_user(session_factory, "maria")
    assert maria.google_subject_id == "sub-maria"
    assert await count_users(session_factory) == 3  # alice, bob, maria: no duplicate

    # Existing password account keeps working too (alice was not touched).
    await login(client, "alice")


async def test_password_account_keeps_password_and_role_when_linked(
    client, google, session_factory, users
) -> None:
    async with session_factory() as session:
        repository = UserRepository(session)
        await repository.update_user(await repository.get_by_username("alice"), email="alice@gmail.com")

    response = await google_sign_in(client, google, sub="sub-alice", email="alice@gmail.com")
    assert response.json()["username"] == "alice"
    assert response.json()["role"] == "site_engineer"
    await login(client, "alice")  # password sign-in still works


async def test_unrelated_accounts_are_not_linked_by_name(client, google, session_factory, users) -> None:
    # "alice" exists without an email; a Google user named Alice must not take it over.
    response = await register(client, google, sub="sub-other", email="alice@gmail.com", name="alice")
    assert response.json()["username"] != "alice"
    assert response.json()["role"] == "pending"
    assert (await get_user(session_factory, "alice")).google_subject_id is None


async def test_email_linked_to_other_google_account_is_rejected(client, google, session_factory) -> None:
    await google_sign_in(client, google)  # juan@gmail.com is linked to google-sub-juan-001
    response = await google_sign_in(client, google, sub="a-different-google-account")
    assert response.status_code == 409
    assert response.json()["error_code"] == "account_conflict"
    assert await count_users(session_factory) == 1


async def test_new_username_never_inherits_legacy_documents(client, google, session_factory) -> None:
    # Documents stored under "juan" before accounts existed must not go to a new user.
    from rag_backend.database.repositories import DocumentMetadataRepository

    async with session_factory() as session:
        await DocumentMetadataRepository(session).create_document("old.pdf", "juan")
    response = await google_sign_in(client, google)
    assert response.json()["username"] == "juan-2"


async def test_inactive_user_is_rejected(client, google, session_factory) -> None:
    first = await register(client, google)
    async with session_factory() as session:
        repository = UserRepository(session)
        await repository.update_user(await repository.get_by_username("juan"), is_active=False)

    response = await google_sign_in(client, google)
    assert response.status_code == 403
    assert response.json()["error_code"] == "account_inactive"
    # The earlier session no longer works either.
    assert (await client.get("/api/v1/auth/me", headers=bearer(first))).status_code == 401


@pytest.mark.parametrize("overrides", [{"email_verified": False}, {"email": None}, {"email_verified": None}])
async def test_missing_or_unverified_email_is_rejected(client, google, session_factory, overrides) -> None:
    response = await google_sign_in(client, google, **overrides)
    assert response.status_code == 403
    assert response.json()["error_code"] == "email_unavailable"
    assert await count_users(session_factory) == 0


# --- State / callback / ID token validation -------------------------------------------


async def test_invalid_state_is_rejected(client, google, session_factory) -> None:
    data, params = await start(client)
    google.claims = claims_for(params["nonce"])
    response = await client.post(
        "/api/v1/auth/google/callback",
        json={"code": "c", "state": "attacker-state", "transaction": data["transaction"]},
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "invalid_state"
    assert google.calls == []  # the code is never sent to Google
    assert await count_users(session_factory) == 0


async def test_tampered_expired_or_wrong_purpose_transaction_is_rejected(client, google) -> None:
    data, params = await start(client)
    body, signature = data["transaction"].split(".")
    expired = create_signed_payload(
        {"state": params["state"], "nonce": "n", "verifier": "v"}, "google-oauth", ttl_seconds=-1
    )
    session_token = create_session_token("alice", "x", 3600)
    for transaction in (f"{body}.{signature[:-2]}AA", expired, session_token, "garbage"):
        response = await client.post(
            "/api/v1/auth/google/callback",
            json={"code": "c", "state": params["state"], "transaction": transaction},
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "invalid_state"
    assert google.calls == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "someone-elses-client-id"},
        {"iss": "https://evil.example.com"},
        {"nonce": "replayed-nonce"},
        {"exp": int(time.time()) - 3600},
        {"sub": None},
        {"aud": [CLIENT_ID, "other-client"], "azp": "other-client"},
    ],
)
async def test_invalid_id_token_claims_are_rejected(client, google, session_factory, overrides) -> None:
    response = await google_sign_in(client, google, **overrides)
    assert response.status_code == 401
    assert response.json()["error_code"] == "google_failed"
    assert await count_users(session_factory) == 0


async def test_google_errors_are_reported_cleanly(client, google) -> None:
    google.error = GoogleSignInError("google_unavailable", "Google could not be reached.", 502)
    response = await google_sign_in(client, google)
    assert response.status_code == 502
    assert response.json() == {"detail": "Google could not be reached.", "error_code": "google_unavailable"}


async def test_client_cannot_supply_identity_or_role(client, google, session_factory) -> None:
    data, params = await start(client)
    google.claims = claims_for(params["nonce"])
    for extra in ({"sub": "forged"}, {"email": "maria@gmail.com"}, {"role": "admin"}, {"id_token": "x.y.z"}):
        response = await client.post(
            "/api/v1/auth/google/callback",
            json={"code": "c", "state": params["state"], "transaction": data["transaction"], **extra},
        )
        assert response.status_code == 422
    assert await count_users(session_factory) == 0


async def test_callback_requires_api_key_when_configured(client, google, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "api_key", "backend-api-key-for-tests")
    assert (await client.post("/api/v1/auth/google/start")).status_code == 401
    response = await client.post(
        "/api/v1/auth/google/callback", json={"code": "c", "state": "s", "transaction": "t"}
    )
    assert response.status_code == 401


# --- Session integration and isolation ------------------------------------------------


async def test_google_session_works_with_existing_middleware(client, google, session_factory, users) -> None:
    juan = await register(client, google)
    # Pending: signed in, but no workspace.
    assert (await client.get("/api/v1/documents", headers=bearer(juan))).status_code == 403

    async with session_factory() as session:
        repository = UserRepository(session)
        await repository.update_user(await repository.get_by_username("juan"), role="site_engineer")

    # Same session, now with the role from the database.
    upload_response = await upload(client, bearer(juan), "juan-notes.txt", b"juan rebar schedule notes")
    assert upload_response.status_code == 200
    assert upload_response.json()["user_id"] == "juan"

    alice = await login(client, "alice")
    alice_docs = (await client.get("/api/v1/documents", headers=alice)).json()
    assert alice_docs == []
    blocked = await client.post(
        "/api/v1/query",
        headers=alice,
        json={"query": "rebar", "file_id": upload_response.json()["file_id"]},
    )
    assert blocked.status_code == 404
    query = await client.post("/api/v1/query", headers=alice, json={"query": "juan rebar schedule"})
    assert "juan rebar schedule notes" not in query.json()["contexts"]
