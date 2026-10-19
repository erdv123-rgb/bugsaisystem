"""The projects' local date (Philippines).

Every project is in the Philippines: Asia/Manila is UTC+8 all year (no daylight saving time),
so a fixed offset is used and no time zone database is needed in the container. Progress
"as of" dates and the contractors' progress notices use this date, never the UTC date (which
is still the previous day until 08:00 in Manila).

Call these through the module (local_time.today()) so tests can replace now_utc.
"""

from datetime import date, datetime, timedelta, timezone

MANILA = timezone(timedelta(hours=8), "Asia/Manila")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def today() -> date:
    """Today's date in Manila."""
    return now_utc().astimezone(MANILA).date()
