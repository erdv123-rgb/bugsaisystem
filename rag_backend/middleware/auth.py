"""Resolve the signed-in user for a request, and enforce roles.

The Next.js server forwards the user's session token as `Authorization: Bearer <token>`
(alongside the shared X-API-Key). The user's identity always comes from this verified
token, never from a user_id sent in the request body or form. The user's role is read
from the database on every request (it is not stored in the token and never taken from
the request), so a role change by an administrator applies immediately. The token's
session must still be active (user_sessions, Stage 7): signing out, or "Log out" by an
administrator, ends it at once. Each signed-in user may make API_RATE_LIMIT_PER_MINUTE
requests per minute (429 above it).

Use these as FastAPI dependencies:
    require_authenticated_user   any signed-in, active user (including "pending")
    require_workspace_user       a user with an assigned role (not "pending")
    require_admin                role "admin"
    require_role("manager"), require_roles("admin", "manager")   specific roles
"""

import hmac
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from rag_backend.database.postgres import get_db_session
from rag_backend.database.repositories import UserRepository, UserSessionRepository
from rag_backend.services import local_time
from rag_backend.services.auth_service import password_fingerprint, read_session_token
from rag_backend.services.security import aware, check_api_rate
from rag_backend.services.roles import ADMIN, ALL_ROLES, PENDING, WORKSPACE_ROLES

bearer_scheme = HTTPBearer(auto_error=False)

PENDING_MESSAGE = (
    "Your account is waiting for an administrator to assign your role. "
    "Please contact the administrator."
)
FORBIDDEN_MESSAGE = "You do not have permission to do that."
# How often a session's "last seen" time is written (not on every request).
LAST_SEEN_EVERY = timedelta(minutes=1)


@dataclass(frozen=True)
class CurrentUser:
    username: str
    role: str
    name: str | None = None
    session_id: str | None = None


def _not_signed_in() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Please sign in to continue.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db_session: AsyncSession = Depends(get_db_session),
) -> CurrentUser:
    if credentials is None:
        raise _not_signed_in()

    claims = read_session_token(credentials.credentials)
    if claims is None:
        raise _not_signed_in()

    user = await UserRepository(db_session).get_by_username(claims.username)
    if (
        user is None
        or not user.is_active
        # Registration is complete only once the account has its own password.
        or not user.password_hash
        or not hmac.compare_digest(password_fingerprint(user.password_hash), claims.password_fingerprint)
    ):
        raise _not_signed_in()

    sessions = UserSessionRepository(db_session)
    user_session = await sessions.get(claims.session_id)
    now = local_time.now_utc()
    if (
        user_session is None
        or user_session.user_id != user.id
        or user_session.revoked_at is not None
        or aware(user_session.expires_at) <= now
    ):
        raise _not_signed_in()

    check_api_rate(user.username)
    if now - aware(user_session.last_seen_at) >= LAST_SEEN_EVERY:
        await sessions.touch(user_session, now)
    return CurrentUser(username=user.username, role=user.role, name=user.name, session_id=user_session.id)


require_authenticated_user = get_current_user


def require_roles(*allowed_roles: str) -> Callable[..., Awaitable[CurrentUser]]:
    """Dependency that allows only signed-in users whose database role is listed."""
    unknown = set(allowed_roles) - set(ALL_ROLES)
    if unknown or not allowed_roles:
        raise ValueError(f"Unknown roles: {sorted(unknown)}")
    allowed = frozenset(allowed_roles)

    async def dependency(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if current_user.role not in allowed:
            detail = PENDING_MESSAGE if current_user.role == PENDING else FORBIDDEN_MESSAGE
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
        return current_user

    return dependency


def require_role(role: str) -> Callable[..., Awaitable[CurrentUser]]:
    return require_roles(role)


require_workspace_user = require_roles(*WORKSPACE_ROLES)
require_admin = require_roles(ADMIN)
