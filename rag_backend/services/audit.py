"""The audit log (Stage 7): who did what, when, from which IP, on which target.

record() adds one entry. By default it commits at once, after the change it describes was saved;
a failure to write the entry is logged and never reaches the user. With commit=False the entry is
committed with the caller's own change (the line links: saved together or not at all).

Entries older than AUDIT_RETENTION_DAYS, and ended sessions, are deleted by cleanup(): at backend
start and once a day (rag_backend.main).
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rag_backend.config.settings import get_settings
from rag_backend.database.models import AuditLogEntry
from rag_backend.database.repositories import AuditLogRepository, UserSessionRepository
from rag_backend.services import local_time
from rag_backend.services.security import client_ip

logger = logging.getLogger(__name__)

# Sign-in and sessions
LOGIN_SUCCESS = "login_success"
LOGIN_FAILED = "login_failed"
ACCOUNT_LOCKED = "account_locked"
ACCOUNT_UNLOCKED = "account_unlocked"
LOGOUT = "logout"
SESSION_ENDED = "session_ended"
PASSWORD_CHANGED = "password_changed"
PROFILE_UPDATED = "profile_updated"
# Accounts
ACCOUNT_CREATED = "account_created"
ACCOUNT_DELETED = "account_deleted"
ACCOUNT_ACTIVATED = "account_activated"
ACCOUNT_DEACTIVATED = "account_deactivated"
ROLE_CHANGED = "role_changed"
# Project data
PROJECT_CREATED = "project_created"
PROJECT_DELETED = "project_deleted"
MEMBERS_CHANGED = "members_changed"
PERT_CPM_UPLOADED = "pert_cpm_uploaded"
PERT_CPM_REIMPORTED = "pert_cpm_reimported"
PERT_CPM_EDITED = "pert_cpm_edited"
SWA_UPLOADED = "swa_uploaded"
SWA_DELETED = "swa_deleted"
LOGBOOK_VERIFIED = "logbook_verified"
LINE_MATCH_APPROVED = "line_match_approved"
LINE_MATCH_CHANGED = "line_match_changed"
LINE_MATCH_REJECTED = "line_match_rejected"
MEMORANDUM_SENT = "memorandum_sent"
MEMORANDUM_DELETED = "memorandum_deleted"
WEEKLY_REPORT_GENERATED = "weekly_report_generated"
WEEKLY_REPORT_DELETED = "weekly_report_deleted"
MONTHLY_REPORT_GENERATED = "monthly_report_generated"
MONTHLY_REPORT_DELETED = "monthly_report_deleted"
CONTRACT_VALUES_CHANGED = "contract_values_changed"

ACTIONS = (
    LOGIN_SUCCESS, LOGIN_FAILED, ACCOUNT_LOCKED, ACCOUNT_UNLOCKED, LOGOUT, SESSION_ENDED, PASSWORD_CHANGED, PROFILE_UPDATED,
    ACCOUNT_CREATED, ACCOUNT_DELETED, ACCOUNT_ACTIVATED, ACCOUNT_DEACTIVATED, ROLE_CHANGED,
    PROJECT_CREATED, PROJECT_DELETED, MEMBERS_CHANGED, PERT_CPM_UPLOADED, PERT_CPM_REIMPORTED, PERT_CPM_EDITED, SWA_UPLOADED, SWA_DELETED,
    LOGBOOK_VERIFIED, LINE_MATCH_APPROVED, LINE_MATCH_CHANGED, LINE_MATCH_REJECTED,
    MEMORANDUM_SENT, MEMORANDUM_DELETED, WEEKLY_REPORT_GENERATED, WEEKLY_REPORT_DELETED,
    MONTHLY_REPORT_GENERATED, MONTHLY_REPORT_DELETED, CONTRACT_VALUES_CHANGED,
)

ACTOR_MAX = 320
CLEANUP_INTERVAL_SECONDS = 24 * 3600
# Ended sessions stay listed this long before they are deleted.
ENDED_SESSIONS_KEPT = timedelta(days=1)


_last_time: datetime | None = None


def _next_time() -> datetime:
    """Now, but always after the previous entry of this process: entries written in one request
    (the clock may not move between them, e.g. on Windows) keep their order."""
    global _last_time
    now = local_time.now_utc()
    if _last_time is not None and _last_time.tzinfo == now.tzinfo and timedelta(0) <= _last_time - now < timedelta(seconds=1):
        now = _last_time + timedelta(microseconds=1)
    _last_time = now
    return now


def entry(
    action: str,
    by: Any = None,
    *,
    actor: str | None = None,
    actor_role: str | None = None,
    target_type: str | None = None,
    target_id: object = None,
    details: dict | None = None,
) -> AuditLogEntry:
    """`by` is the signed-in user (anything with username and role); `actor` overrides it (for
    example what was typed at a failed sign-in)."""
    name = actor if actor is not None else getattr(by, "username", None)
    return AuditLogEntry(
        created_at=_next_time(),
        actor=name[:ACTOR_MAX] if name else None,
        actor_role=actor_role if actor_role is not None else getattr(by, "role", None),
        ip_address=client_ip(),
        action=action,
        target_type=target_type,
        target_id=None if target_id is None else str(target_id)[:255],
        details=details or None,
    )


async def record(session: AsyncSession, action: str, by: Any = None, *, commit: bool = True, **fields) -> None:
    session.add(entry(action, by, **fields))
    if not commit:
        return
    try:
        await session.commit()
    except Exception:
        await session.rollback()
        logger.exception("Audit log entry %s could not be saved", action)


async def cleanup(session_factory: async_sessionmaker[AsyncSession]) -> tuple[int, int]:
    """Delete audit entries older than AUDIT_RETENTION_DAYS and long-ended sessions."""
    now = local_time.now_utc()
    async with session_factory() as session:
        entries = await AuditLogRepository(session).purge(now - timedelta(days=get_settings().audit_retention_days))
        sessions = await UserSessionRepository(session).purge_ended(now - ENDED_SESSIONS_KEPT)
    if entries or sessions:
        logger.info("Audit cleanup: %d old entries and %d ended sessions deleted", entries, sessions)
    return entries, sessions


async def run_cleanup_daily(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """At start, then once a day; a failure is logged and tried again the next day."""
    while True:
        try:
            await cleanup(session_factory)
        except Exception:
            logger.exception("Audit cleanup failed")
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)
