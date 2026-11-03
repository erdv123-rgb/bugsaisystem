"""Admin security monitoring (Stage 7): lockout and unlock, rate limits, the audit log, sessions
ended by an admin, and the admin-only security panel."""

from datetime import date, datetime, timedelta, timezone

import pytest
from conftest import PASSWORDS, login
from sqlalchemy import select
from test_google_oauth import google, google_sign_in, register  # noqa: F401 (google is a fixture)

from rag_backend.config.settings import get_settings
from rag_backend.database.models import AuditLogEntry, UserSession
from rag_backend.database.repositories import UserRepository
from rag_backend.services import audit, local_time, security
from rag_backend.services.auth_service import create_session_token, hash_password

ADMIN_PASSWORD = "carol-admin-password-1"
LOGIN = "/api/v1/auth/login"


@pytest.fixture
async def admin(users, session_factory):
    async with session_factory() as session:
        await UserRepository(session).create_user("carol", hash_password(ADMIN_PASSWORD), role="admin")
    return "carol"


@pytest.fixture
def clock(monkeypatch):
    """Moves local_time.now_utc (the lockout, sessions and audit times) and the rate limiters."""

    class Clock:
        def __init__(self) -> None:
            self.now = datetime(2026, 11, 3, 2, 0, tzinfo=timezone.utc)
            self.monotonic = 1000.0

        def advance(self, seconds: float) -> None:
            self.now += timedelta(seconds=seconds)
            self.monotonic += seconds

    moving = Clock()
    monkeypatch.setattr(local_time, "now_utc", lambda: moving.now)
    monkeypatch.setattr(security.sign_in_limiter, "clock", lambda: moving.monotonic)
    monkeypatch.setattr(security.api_limiter, "clock", lambda: moving.monotonic)
    return moving


async def admin_headers(client) -> dict:
    return await login(client, "carol", ADMIN_PASSWORD)


async def wrong(client, username: str = "alice", ip: str | None = None):
    headers = {"X-Client-IP": ip} if ip else None
    return await client.post(LOGIN, json={"username": username, "password": "not-the-password"}, headers=headers)


async def entries(session_factory, action: str | None = None) -> list[AuditLogEntry]:
    async with session_factory() as session:
        query = select(AuditLogEntry).order_by(AuditLogEntry.created_at, AuditLogEntry.id)
        if action:
            query = query.where(AuditLogEntry.action == action)
        return list((await session.execute(query)).scalars().all())


# --- Lockout ------------------------------------------------------------------------------


async def test_five_wrong_passwords_lock_the_account_for_30_seconds(client, users, clock, session_factory) -> None:
    for _ in range(4):
        assert (await wrong(client)).status_code == 401
    locked = await wrong(client)
    assert locked.status_code == 423
    assert locked.json()["detail"] == "Account temporarily locked, try again in 30 seconds."
    assert locked.headers["Retry-After"] == "30"

    # Even the right password is refused while locked, with the time left.
    clock.advance(10)
    response = await client.post(LOGIN, json={"username": "alice", "password": PASSWORDS["alice"]})
    assert response.status_code == 423
    assert response.json()["detail"] == "Account temporarily locked, try again in 20 seconds."
    clock.advance(19.5)
    response = await client.post(LOGIN, json={"username": "alice", "password": PASSWORDS["alice"]})
    assert response.json()["detail"] == "Account temporarily locked, try again in 1 second."

    # After 30 seconds the right password works and the count starts again.
    clock.advance(0.5)
    await login(client, "alice")
    async with session_factory() as session:
        alice = await UserRepository(session).get_by_username("alice")
        assert (alice.failed_login_count, alice.locked_until) == (0, None)
    assert [e.details["reason"] for e in await entries(session_factory, audit.LOGIN_FAILED)] == ["wrong_password"] * 5 + ["locked"] * 2
    [lock] = await entries(session_factory, audit.ACCOUNT_LOCKED)
    assert (lock.target_id, lock.details) == ("alice", {"attempts": 5, "seconds": 30})


async def test_a_successful_sign_in_resets_the_count(client, users, clock) -> None:
    for _ in range(4):
        await wrong(client)
    await login(client, "alice")
    for _ in range(4):
        assert (await wrong(client)).status_code == 401  # not locked: the count started again


async def test_unknown_accounts_are_never_locked_and_other_accounts_are_not_affected(client, users, clock) -> None:
    for _ in range(6):
        assert (await wrong(client, "mallory")).status_code == 401
    for _ in range(5):
        await wrong(client, "alice")
    await login(client, "bob")


async def test_admin_unlocks_early(client, admin, clock, session_factory) -> None:
    for _ in range(5):
        await wrong(client)
    headers = await admin_headers(client)
    [locked] = (await client.get("/api/v1/admin/security/locked", headers=headers)).json()
    assert (locked["username"], locked["seconds_left"]) == ("alice", 30)

    clock.advance(5)
    response = await client.post("/api/v1/admin/users/alice/unlock", headers=headers)
    assert response.status_code == 200
    assert (await client.get("/api/v1/admin/security/locked", headers=headers)).json() == []
    await login(client, "alice")
    [unlock] = await entries(session_factory, audit.ACCOUNT_UNLOCKED)
    assert (unlock.actor, unlock.target_id) == ("carol", "alice")


async def test_a_lock_runs_out_on_its_own(client, admin, clock) -> None:
    for _ in range(5):
        await wrong(client)
    headers = await admin_headers(client)
    clock.advance(30)
    assert (await client.get("/api/v1/admin/security/locked", headers=headers)).json() == []


async def test_lockout_settings_are_read_from_the_environment(client, users, clock, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "lockout_max_attempts", 2)
    monkeypatch.setattr(get_settings(), "lockout_seconds", 90)
    assert (await wrong(client)).status_code == 401
    response = await wrong(client)
    assert (response.status_code, response.json()["detail"]) == (423, "Account temporarily locked, try again in 90 seconds.")


async def test_google_sign_in_respects_the_lock(client, google, clock, session_factory) -> None:  # noqa: F811
    await register(client, google)  # juan: Google-verified, with a system password
    async with session_factory() as session:
        repository = UserRepository(session)
        await repository.update_user(await repository.get_by_username("juan"), role="site_engineer")
    for _ in range(5):
        await wrong(client, "juan")
    response = await google_sign_in(client, google)
    assert response.status_code == 423
    assert response.json() == {"detail": "Account temporarily locked, try again in 30 seconds.", "error_code": "account_locked"}
    clock.advance(30)
    assert (await google_sign_in(client, google)).status_code == 200
    [created] = await entries(session_factory, audit.ACCOUNT_CREATED)
    assert (created.target_id, created.details) == ("juan", {"source": "google", "role": "pending"})


# --- Rate limits --------------------------------------------------------------------------


async def test_sign_in_attempts_are_limited_per_ip(client, users, clock, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "login_rate_limit_per_minute", 3)
    for _ in range(3):
        assert (await wrong(client, "mallory", ip="203.0.113.7")).status_code == 401
    limited = await client.post(LOGIN, json={"username": "alice", "password": PASSWORDS["alice"]}, headers={"X-Client-IP": "203.0.113.7"})
    assert limited.status_code == 429
    assert limited.json()["detail"] == "Too many sign-in attempts from your network. Try again in 60 seconds."
    assert limited.headers["Retry-After"] == "60"

    # Another IP is not affected; the window slides.
    assert (await client.post(LOGIN, json={"username": "alice", "password": PASSWORDS["alice"]}, headers={"X-Client-IP": "198.51.100.2"})).status_code == 200
    clock.advance(45)
    assert "15 seconds" in (await wrong(client, ip="203.0.113.7")).json()["detail"]
    clock.advance(15)
    assert (await wrong(client, ip="203.0.113.7")).status_code == 401


async def test_api_requests_are_limited_per_user(client, users, clock, monkeypatch) -> None:
    alice, bob = await login(client, "alice"), await login(client, "bob")
    monkeypatch.setattr(get_settings(), "api_rate_limit_per_minute", 3)
    for _ in range(3):
        assert (await client.get("/api/v1/auth/me", headers=alice)).status_code == 200
    limited = await client.get("/api/v1/auth/me", headers=alice)
    assert limited.status_code == 429
    assert limited.json()["detail"] == "Too many requests. Please wait 60 seconds and try again."
    assert (await client.get("/api/v1/auth/me", headers=bob)).status_code == 200
    clock.advance(60)
    assert (await client.get("/api/v1/auth/me", headers=alice)).status_code == 200


def test_rate_limiter_counts_a_sliding_minute() -> None:
    now = [0.0]
    limiter = security.RateLimiter(clock=lambda: now[0])
    assert [limiter.hit("k", 2) for _ in range(3)] == [0, 0, 60]
    now[0] = 59.2
    assert limiter.hit("k", 2) == 1
    now[0] = 60.0
    assert limiter.hit("k", 2) == 0
    assert limiter.hit("other", 2) == 0


# --- Sessions -----------------------------------------------------------------------------


async def test_admin_ends_a_session_immediately(client, admin, session_factory) -> None:
    first, second = await login(client, "alice"), await login(client, "alice")
    headers = await admin_headers(client)
    sessions = (await client.get("/api/v1/admin/sessions", headers=headers)).json()
    alice_sessions = [s for s in sessions if s["username"] == "alice"]
    assert len(alice_sessions) == 2
    [own] = [s for s in sessions if s["current"]]
    assert own["username"] == "carol"

    async with session_factory() as session:
        first_id = (await session.execute(select(UserSession.id).order_by(UserSession.created_at).limit(1))).scalar_one()
    response = await client.post(f"/api/v1/admin/sessions/{first_id}/revoke", headers=headers)
    assert response.status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=first)).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=second)).status_code == 200  # other sessions stay
    assert first_id not in {s["id"] for s in (await client.get("/api/v1/admin/sessions", headers=headers)).json()}
    assert (await client.post(f"/api/v1/admin/sessions/{first_id}/revoke", headers=headers)).status_code == 404
    assert (await client.post(f"/api/v1/admin/sessions/{own['id']}/revoke", headers=headers)).status_code == 409
    [ended] = await entries(session_factory, audit.SESSION_ENDED)
    assert (ended.actor, ended.target_id, ended.details) == ("carol", first_id, {"username": "alice"})


async def test_sign_out_ends_the_session_on_the_server(client, users, session_factory) -> None:
    headers = await login(client, "alice")
    assert (await client.post("/api/v1/auth/logout", headers=headers)).status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401
    [entry] = await entries(session_factory, audit.LOGOUT)
    assert entry.actor == "alice"


async def test_tokens_without_a_session_are_refused(client, users, session_factory) -> None:
    async with session_factory() as session:
        alice = await UserRepository(session).get_by_username("alice")
    # A token from before Stage 7 (no session id), and one naming a session that does not exist.
    for session_id in ("", "no-such-session"):
        token = create_session_token("alice", alice.password_hash, 3600, session_id)
        assert (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})).status_code == 401


# --- Audit log ----------------------------------------------------------------------------


async def test_sign_ins_are_recorded_with_the_client_ip(client, users, session_factory) -> None:
    await client.post(LOGIN, json={"username": "alice", "password": PASSWORDS["alice"]}, headers={"X-Client-IP": "203.0.113.9"})
    await wrong(client, "mallory", ip="not-an-ip")
    success, failure = await entries(session_factory)
    assert (success.action, success.actor, success.actor_role, success.ip_address) == ("login_success", "alice", "site_engineer", "203.0.113.9")
    assert success.details == {"method": "password"}
    # An invalid X-Client-IP is ignored: the connecting address is used.
    assert (failure.action, failure.actor, failure.ip_address) == ("login_failed", "mallory", "127.0.0.1")
    assert failure.details == {"method": "password", "reason": "unknown_account"}


async def test_account_and_project_changes_are_recorded(client, admin, session_factory) -> None:
    headers = await admin_headers(client)
    await client.patch("/api/v1/admin/users/alice", headers=headers, json={"role": "contractor"})
    await client.patch("/api/v1/admin/users/alice", headers=headers, json={"is_active": False})
    await client.patch("/api/v1/admin/users/alice", headers=headers, json={"is_active": True, "role": "site_engineer"})

    bob = await login(client, "bob")
    project = (await client.post("/api/v1/projects", headers=bob, json={
        "project_code": "PRJ-7", "name": "Gym", "location": "Campus", "start_date": "2026-01-05", "end_date": "2026-12-31", "status": "ongoing",
    })).json()
    async with session_factory() as session:
        alice_id = str((await UserRepository(session).get_by_username("alice")).id)
    assert (await client.post(f"/api/v1/projects/{project['id']}/members", headers=bob, json={"user_id": alice_id})).status_code == 201
    assert (await client.delete(f"/api/v1/projects/{project['id']}/members/{alice_id}", headers=bob)).status_code == 200
    assert (await client.delete(f"/api/v1/projects/{project['id']}", headers=bob)).status_code == 200

    recorded = [(e.action, e.actor, e.target_id, e.details) for e in await entries(session_factory) if not e.action.startswith("login")]
    assert recorded[:4] == [
        ("role_changed", "carol", "alice", {"from": "site_engineer", "to": "contractor"}),
        ("account_deactivated", "carol", "alice", None),
        ("role_changed", "carol", "alice", {"from": "contractor", "to": "site_engineer"}),
        ("account_activated", "carol", "alice", None),
    ]
    assert [r[0] for r in recorded[4:]] == ["project_created", "members_changed", "members_changed", "project_deleted"]
    assert recorded[5][3] == {"project_code": "PRJ-7", "added": "alice", "role": "site_engineer"}
    assert recorded[6][3] == {"project_code": "PRJ-7", "removed": "alice"}
    assert recorded[7][2] == project["id"] and recorded[7][3]["project_code"] == "PRJ-7"


async def test_account_deletion_is_recorded(client, admin, session_factory) -> None:
    headers = await admin_headers(client)
    await login(client, "alice")  # a session row: deleted with the account
    response = await client.request("DELETE", "/api/v1/admin/users/alice", headers=headers, json={"confirm_username": "alice"})
    assert response.status_code == 200, response.text
    [deleted] = await entries(session_factory, audit.ACCOUNT_DELETED)
    assert (deleted.actor, deleted.target_id, deleted.details["role"]) == ("carol", "alice", "site_engineer")


async def test_audit_log_filters_and_pages(client, admin, clock, session_factory) -> None:
    await admin_headers(client)  # login_success by carol, 2026-11-03 10:00 Manila
    clock.advance(24 * 3600)
    for _ in range(3):
        await wrong(client, "alice")  # 2026-11-04 (Manila)
    clock.advance(1)
    headers = await admin_headers(client)  # the first session expired (SESSION_TTL_HOURS=1)

    async def page(**params):
        response = await client.get("/api/v1/admin/audit", headers=headers, params=params)
        assert response.status_code == 200, response.text
        return response.json()

    everything = await page(page_size=2)
    assert (everything["total"], len(everything["entries"]), everything["page"]) == (5, 2, 1)
    assert [e["action"] for e in everything["entries"]] == ["login_success", "login_failed"]  # newest first
    assert audit.LOGIN_FAILED in everything["actions"]
    assert len((await page(page_size=2, page=3))["entries"]) == 1
    assert (await page(user="ALICE"))["total"] == 3
    assert (await page(user="carol", action="login_success"))["total"] == 2
    assert (await page(date_from="2026-11-04"))["total"] == 4
    assert (await page(date_to="2026-11-03"))["total"] == 1
    assert (await page(date_from="2026-11-05"))["total"] == 0
    bad = await client.get("/api/v1/admin/audit", headers=headers, params={"action": "anything"})
    assert bad.status_code == 422


async def test_failed_logins_are_counted_per_account_and_ip(client, admin, session_factory) -> None:
    for ip in ("203.0.113.1", "203.0.113.1", "203.0.113.2"):
        await wrong(client, "alice", ip=ip)
    await wrong(client, "mallory", ip="203.0.113.1")
    body = (await client.get("/api/v1/admin/security/failed-logins", headers=await admin_headers(client))).json()
    assert len(body["recent"]) == 4
    assert [(c["value"], c["attempts"]) for c in body["by_account"]] == [("alice", 3), ("mallory", 1)]
    assert [(c["value"], c["attempts"]) for c in body["by_ip"]] == [("203.0.113.1", 3), ("203.0.113.2", 1)]


async def test_old_entries_and_ended_sessions_are_cleaned_up(users, session_factory, monkeypatch) -> None:
    now = datetime(2026, 11, 3, tzinfo=timezone.utc)
    monkeypatch.setattr(local_time, "now_utc", lambda: now)
    async with session_factory() as session:
        alice = await UserRepository(session).get_by_username("alice")
        for days in (366, 364):
            entry = audit.entry(audit.LOGOUT, actor="alice")
            entry.created_at = now - timedelta(days=days)
            session.add(entry)
        for sid, expires in (("expired", now - timedelta(days=2)), ("active", now + timedelta(hours=1))):
            session.add(UserSession(id=sid, user_id=alice.id, username="alice", expires_at=expires))
        await session.commit()
    assert await audit.cleanup(session_factory) == (1, 1)
    assert [e.created_at.date() for e in await entries(session_factory)] == [date(2025, 11, 4)]


# --- Admin only ---------------------------------------------------------------------------

ADMIN_ENDPOINTS = [
    ("GET", "/api/v1/admin/security/failed-logins"),
    ("GET", "/api/v1/admin/security/locked"),
    ("GET", "/api/v1/admin/audit"),
    ("GET", "/api/v1/admin/sessions"),
    ("POST", "/api/v1/admin/sessions/any/revoke"),
    ("POST", "/api/v1/admin/users/alice/unlock"),
]


@pytest.mark.parametrize("username", ["alice", "bob"])
async def test_the_security_panel_is_admin_only(client, users, username) -> None:
    headers = await login(client, username)
    for method, path in ADMIN_ENDPOINTS:
        assert (await client.request(method, path, headers=headers)).status_code == 403, path
        assert (await client.request(method, path)).status_code == 401, path


async def test_the_admin_still_sees_no_project_data(client, admin) -> None:
    headers = await admin_headers(client)
    assert (await client.get("/api/v1/projects", headers=headers)).status_code == 403


async def test_audit_log_pages_of_25_with_previous_and_next(client, admin, session_factory) -> None:
    # The panel asks for page_size=25 (AUDIT_PAGE_SIZE); 30 entries make two pages.
    async with session_factory() as session:
        for _ in range(29):
            session.add(audit.entry(audit.LOGOUT, actor="alice"))
        await session.commit()
    headers = await admin_headers(client)  # the 30th entry (newest)

    async def page(number: int) -> dict:
        response = await client.get("/api/v1/admin/audit", headers=headers, params={"page": number, "page_size": 25})
        assert response.status_code == 200, response.text
        return response.json()

    first, second, beyond = await page(1), await page(2), await page(3)
    assert (first["total"], len(first["entries"]), len(second["entries"]), beyond["entries"]) == (30, 25, 5, [])
    assert first["entries"][0]["action"] == "login_success"  # newest first
    assert not {e["id"] for e in first["entries"]} & {e["id"] for e in second["entries"]}  # no entry on both pages
    times = [e["created_at"] for e in first["entries"] + second["entries"]]
    assert times == sorted(times, reverse=True)  # page 2 continues where page 1 stopped
