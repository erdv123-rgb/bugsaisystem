"""Sign-in protection (Stage 7): the client's IP for the request, rate limits and account lockout.

- Client IP: the Next.js server sends the browser's IP as X-Client-IP. It is read only on requests
  that passed the API-key check (the router's first dependency), so only the Next.js server can set
  it; without it, the connecting address is used. It is kept for the request in a context variable,
  so the audit log and the rate limits read it without every endpoint taking the request.
- Rate limits: a sliding one-minute window per key, in memory. The counts are per backend process
  and start again after a restart (one backend container: decision B of Stage 7).
- Lockout: LOCKOUT_MAX_ATTEMPTS wrong passwords in a row lock the account for LOCKOUT_SECONDS.

Times come from local_time.now_utc() and RateLimiter.clock, so tests can move the clock.
"""

import ipaddress
import math
import time
from collections import deque
from collections.abc import Callable
from contextvars import ContextVar
from datetime import datetime, timezone

from fastapi import Header, HTTPException, Request

from rag_backend.config.settings import get_settings

USER_AGENT_MAX = 255
# Error codes of the Google sign-in (shown on the sign-in page; see src/lib/auth-errors.ts).
ACCOUNT_LOCKED = "account_locked"
RATE_LIMITED = "too_many_attempts"

_client_ip: ContextVar[str | None] = ContextVar("client_ip", default=None)
_client_user_agent: ContextVar[str | None] = ContextVar("client_user_agent", default=None)


def _valid_ip(value: str | None) -> str | None:
    try:
        return str(ipaddress.ip_address((value or "").strip()))
    except ValueError:
        return None


async def capture_client(
    request: Request,
    x_client_ip: str | None = Header(default=None, alias="X-Client-IP"),
    x_client_user_agent: str | None = Header(default=None, alias="X-Client-User-Agent"),
) -> None:
    """Router dependency (after verify_api_key): remember the client's IP and browser."""
    ip = _valid_ip(x_client_ip) or _valid_ip(request.client.host if request.client else None)
    agent = (x_client_user_agent or request.headers.get("User-Agent") or "").strip()[:USER_AGENT_MAX]
    _client_ip.set(ip)
    _client_user_agent.set(agent or None)


def client_ip() -> str | None:
    return _client_ip.get()


def client_user_agent() -> str | None:
    return _client_user_agent.get()


def _seconds_text(seconds: int) -> str:
    return f"{seconds} second{'' if seconds == 1 else 's'}"


class RateLimiter:
    """At most `limit` hits per key in any 60 seconds (in memory)."""

    WINDOW_SECONDS = 60.0
    PRUNE_ABOVE_KEYS = 10_000

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._hits: dict[str, deque[float]] = {}

    def hit(self, key: str, limit: int) -> int:
        """Count a hit; 0 when allowed, else the seconds until the next hit is allowed (not counted)."""
        now = self.clock()
        if len(self._hits) > self.PRUNE_ABOVE_KEYS:
            self._prune(now)
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= limit:
            return max(1, math.ceil(hits[0] + self.WINDOW_SECONDS - now))
        hits.append(now)
        return 0

    def _prune(self, now: float) -> None:
        for key in [key for key, hits in self._hits.items() if not hits or hits[-1] <= now - self.WINDOW_SECONDS]:
            del self._hits[key]

    def reset(self) -> None:
        self._hits.clear()


sign_in_limiter = RateLimiter()
api_limiter = RateLimiter()


def _too_many(message: str, retry_after: int) -> HTTPException:
    return HTTPException(status_code=429, detail=message, headers={"Retry-After": str(retry_after)})


def sign_in_wait() -> int:
    """Count a sign-in attempt from the client IP (LOGIN_RATE_LIMIT_PER_MINUTE); 0 when allowed,
    else the seconds to wait."""
    return sign_in_limiter.hit(client_ip() or "unknown", get_settings().login_rate_limit_per_minute)


def sign_in_limited_message(wait: int) -> str:
    return f"Too many sign-in attempts from your network. Try again in {_seconds_text(wait)}."


async def limit_sign_in() -> None:
    """Dependency of the password sign-in endpoints (the Google callback answers with its own
    error code instead)."""
    wait = sign_in_wait()
    if wait:
        raise _too_many(sign_in_limited_message(wait), wait)


def check_api_rate(username: str) -> None:
    """API_RATE_LIMIT_PER_MINUTE requests per signed-in user (called by get_current_user)."""
    wait = api_limiter.hit(username, get_settings().api_rate_limit_per_minute)
    if wait:
        raise _too_many(f"Too many requests. Please wait {_seconds_text(wait)} and try again.", wait)


def aware(moment: datetime) -> datetime:
    # SQLite returns naive datetimes; every stored time is UTC.
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def lock_seconds_left(locked_until: datetime | None, now: datetime) -> int:
    """Whole seconds (rounded up) the account stays locked; 0 when it is not locked."""
    if locked_until is None:
        return 0
    left = (aware(locked_until) - now).total_seconds()
    return math.ceil(left) if left > 0 else 0


def locked_message(seconds: int) -> str:
    return f"Account temporarily locked, try again in {_seconds_text(seconds)}."


def account_locked(seconds: int) -> HTTPException:
    return HTTPException(status_code=423, detail=locked_message(seconds), headers={"Retry-After": str(seconds)})
