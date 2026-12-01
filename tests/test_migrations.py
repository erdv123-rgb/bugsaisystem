"""The migrations agree with the models (the tests create the tables from the models, so a
migration that drifts from them would only fail on the real PostgreSQL database)."""

import importlib.util
from pathlib import Path

from rag_backend.database.models import (
    ACTIVITY_SOURCE_CHECK_SQL,
    LINE_LINK_FIELDS_CHECK_SQL,
    NOTIFICATION_FIELDS_CHECK_SQL,
    DailyLogbook,
    DssDocument,
    LogbookLineLink,
    LogbookLineMatch,
    ProjectActivity,
    ProjectLetter,
    ProjectSchedulePeriod,
    WeeklyReport,
    ContractChange,
    MonthlyReport,
    AuditLogEntry,
    User,
    UserSession,
    SwaUpload,
)
from rag_backend.services.roles import (
    DSS_DOCUMENT_KINDS,
    DSS_DOCUMENT_STATUSES,
    LETTER_BODY_MAX,
    LETTER_CATEGORIES,
    LINE_MATCH_DECISIONS,
    LINE_MATCH_HINTS,
    LINE_MATCHING_STATUSES,
    MANUAL_LETTER_CATEGORIES,
    MEMO_NOTES_MAX,
    MEMO_TYPES,
    NOTIFICATION_KINDS,
)

VERSIONS = Path(__file__).resolve().parent.parent / "migrations" / "versions"


def load(filename: str):
    spec = importlib.util.spec_from_file_location(filename.removesuffix(".py"), VERSIONS / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_0012_follows_0011_and_matches_the_notification_model() -> None:
    previous = load("0011_progress_status_notifications.py")
    migration = load("0012_plan_change_notifications.py")
    assert migration.down_revision == previous.revision
    assert len(migration.revision) <= 32  # alembic_version.version_num is VARCHAR(32)
    assert migration.FIELDS_CHECK == NOTIFICATION_FIELDS_CHECK_SQL
    assert migration.OLD_FIELDS_CHECK == previous.FIELDS_CHECK  # the downgrade restores 0011 exactly
    assert migration.KINDS == "kind IN (" + ", ".join(f"'{kind}'" for kind in NOTIFICATION_KINDS) + ")"


def test_0013_follows_0012_and_matches_the_activity_model() -> None:
    previous = load("0006_add_project_activities.py")
    migration = load("0013_imported_schedules.py")
    assert migration.down_revision == load("0012_plan_change_notifications.py").revision
    assert len(migration.revision) <= 32
    assert migration.SOURCE_CHECK == ACTIVITY_SOURCE_CHECK_SQL
    assert migration.OLD_SOURCE_CHECK == previous.SOURCE_CHECK  # the downgrade restores 0006 exactly
    assert ProjectActivity.__table__.c.total_float.nullable is True


def test_0014_follows_0013_and_matches_the_letter_model() -> None:
    migration = load("0014_keep_letters_of_deleted_users.py")
    assert migration.down_revision == load("0013_imported_schedules.py").revision
    assert len(migration.revision) <= 32
    columns = ProjectLetter.__table__.c
    assert columns.recipient_id.nullable is True and columns.recipient_username.nullable is False
    (foreign_key,) = columns.recipient_id.foreign_keys
    assert (foreign_key.name, foreign_key.ondelete) == (migration.FOREIGN_KEY, "SET NULL")


def test_0015_follows_0014_and_matches_the_link_match_and_period_models() -> None:
    migration = load("0015_progress_from_work_days.py")
    assert migration.down_revision == load("0014_keep_letters_of_deleted_users.py").revision
    assert len(migration.revision) <= 32
    assert migration.FIELDS_CHECK == LINE_LINK_FIELDS_CHECK_SQL
    assert migration.OLD_FIELDS_CHECK == load("0010_add_logbook_line_links.py").FIELDS_CHECK  # the downgrade restores 0010 exactly
    assert migration.HINT_CHECK == "status_hint IS NULL OR status_hint IN (" + ", ".join(f"'{h}'" for h in LINE_MATCH_HINTS) + ")"
    assert migration.DECISION_CHECK == "decision IN (" + ", ".join(f"'{d}'" for d in LINE_MATCH_DECISIONS) + ")"
    assert LogbookLineLink.__table__.c.completed.nullable is False
    assert {c.name for c in LogbookLineMatch.__table__.c} == {
        "id", "project_id", "logbook_id", "category", "line_index", "line_text", "activity_code", "confidence", "reason",
        "status_hint", "model", "created_at", "decision", "decided_by", "decided_at",
    }
    assert {c.name for c in ProjectSchedulePeriod.__table__.c} == {"id", "project_id", "sort_order", "label", "start_date", "end_date"}


def test_0016_follows_0015_and_matches_the_logbook_model() -> None:
    migration = load("0016_logbook_matching_status.py")
    assert migration.down_revision == load("0015_progress_from_work_days.py").revision
    assert len(migration.revision) <= 32
    assert migration.STATUS_CHECK == "matching_status IN (" + ", ".join(f"'{s}'" for s in LINE_MATCHING_STATUSES) + ")"
    columns = DailyLogbook.__table__.c
    assert columns.matching_status.nullable is False and columns.matching_status.server_default.arg == "idle"
    assert (columns.matching_error.type.length, columns.matching_error.nullable) == (300, True)
    assert columns.matching_started_at.nullable is True and columns.matching_finished_at.nullable is True


def test_0017_follows_0016_and_matches_the_logbook_model() -> None:
    migration = load("0017_logbook_matching_batches.py")
    assert migration.down_revision == load("0016_logbook_matching_status.py").revision
    assert len(migration.revision) <= 32
    columns = DailyLogbook.__table__.c
    assert columns.matching_failed_lines.nullable is True and columns.matching_heartbeat_at.nullable is True


def test_0018_follows_0017_and_matches_the_dss_document_and_letter_models() -> None:
    migration = load("0018_dss_documents.py")
    assert migration.down_revision == load("0017_logbook_matching_batches.py").revision
    assert len(migration.revision) <= 32
    in_list = lambda column, values: f"{column} IN (" + ", ".join(f"'{value}'" for value in values) + ")"  # noqa: E731
    assert migration.NEW_CATEGORIES == in_list("category", LETTER_CATEGORIES)
    assert migration.OLD_CATEGORIES == in_list("category", MANUAL_LETTER_CATEGORIES)
    assert migration.KIND_CHECK == in_list("kind", DSS_DOCUMENT_KINDS)
    assert migration.STATUS_CHECK == in_list("status", DSS_DOCUMENT_STATUSES)
    assert ProjectLetter.__table__.c.body.type.length == LETTER_BODY_MAX == 20000
    assert {c.name for c in DssDocument.__table__.c} - {"memo_type", "notes", "cited_body"} == {  # those three: 0019
        "id", "project_id", "kind", "status", "memo_date", "as_of", "recipient_id", "recipient_username", "subject", "body", "facts",
        "content", "model", "error", "started_at", "generated_at", "created_by", "created_at", "updated_by", "updated_at", "sent_by",
        "sent_at", "letter_id",
    }
    assert DssDocument.__table__.c.body.type.length == LETTER_BODY_MAX


def test_0019_follows_0018_and_matches_the_dss_document_model() -> None:
    migration = load("0019_daily_memo_types.py")
    assert migration.down_revision == load("0018_dss_documents.py").revision
    assert len(migration.revision) <= 32
    assert migration.MEMO_TYPE_CHECK == "memo_type IN (" + ", ".join(f"'{memo_type}'" for memo_type in MEMO_TYPES) + ")"
    columns = DssDocument.__table__.c
    assert (columns.memo_type.type.length, columns.memo_type.nullable) == (32, True)
    assert (columns.notes.type.length, columns.notes.nullable) == (MEMO_NOTES_MAX, True) and MEMO_NOTES_MAX == 2000
    assert (columns.cited_body.type.length, columns.cited_body.nullable) == (LETTER_BODY_MAX, True)


def test_0020_follows_0019_and_matches_the_weekly_report_model() -> None:
    migration = load("0020_weekly_reports.py")
    assert migration.down_revision == load("0019_daily_memo_types.py").revision
    assert len(migration.revision) <= 32
    assert {c.name for c in WeeklyReport.__table__.c} == {"id", "project_id", "week_start", "week_end", "war_no", "content", "created_by", "created_at"}
    assert not any(column.nullable for column in WeeklyReport.__table__.c)


def test_0021_follows_0020_and_matches_the_models() -> None:
    migration = load("0021_monthly_reports.py")
    assert migration.down_revision == load("0020_weekly_reports.py").revision
    assert len(migration.revision) <= 32
    assert {c.name for c in ContractChange.__table__.c} == {
        "id", "project_id", "revised_contract_amount", "suspension_days", "extension_days", "created_by", "created_at",
    }
    assert [c.name for c in ContractChange.__table__.c if c.nullable] == ["revised_contract_amount"]
    assert {c.name for c in MonthlyReport.__table__.c} == {"id", "project_id", "month_start", "as_of", "mpr_no", "content", "created_by", "created_at"}
    assert not any(column.nullable for column in MonthlyReport.__table__.c)


def test_0022_follows_0021_and_matches_the_activity_model() -> None:
    migration = load("0022_activity_bar_segments.py")
    assert migration.down_revision == load("0021_monthly_reports.py").revision
    assert len(migration.revision) <= 32
    assert ProjectActivity.__table__.c.bar_segments.nullable


def test_0023_follows_0022_and_keeps_project_files() -> None:
    migration = load("0023_remove_personal_documents.py")
    assert migration.down_revision == load("0022_activity_bar_segments.py").revision
    assert len(migration.revision) <= 32
    assert migration.PERSONAL == "document_type IS NULL AND project_id IS NULL"


def test_0025_follows_0023_and_matches_the_security_models() -> None:
    # 0024 is Stage 5 (another branch); once it is merged, 0025 follows it instead.
    migration = load("0025_security_monitoring.py")
    assert migration.down_revision == load("0023_remove_personal_documents.py").revision
    assert len(migration.revision) <= 32
    assert {"failed_login_count", "locked_until"} <= {c.name for c in User.__table__.c}
    assert not User.__table__.c.failed_login_count.nullable and User.__table__.c.locked_until.nullable
    assert {c.name for c in UserSession.__table__.c} == {
        "id", "user_id", "username", "created_at", "last_seen_at", "expires_at", "ip_address", "user_agent", "revoked_at", "revoked_by",
    }
    assert {c.name for c in UserSession.__table__.c if c.nullable} == {"ip_address", "user_agent", "revoked_at", "revoked_by"}
    assert {c.name for c in AuditLogEntry.__table__.c} == {
        "id", "created_at", "actor", "actor_role", "ip_address", "action", "target_type", "target_id", "details",
    }
    assert {c.name for c in AuditLogEntry.__table__.c if not c.nullable} == {"id", "created_at", "action"}


def test_0026_follows_0025_and_matches_the_swa_upload_model() -> None:
    migration = load("0026_swa_uploads.py")
    assert migration.down_revision == load("0025_security_monitoring.py").revision
    assert len(migration.revision) <= 32
    assert {c.name for c in SwaUpload.__table__.c} == {
        "id", "project_id", "as_of", "filename", "file_hash", "storage_key", "content", "actual_percent", "uploaded_by", "uploaded_at",
    }
    assert {column.name for column in SwaUpload.__table__.c if column.nullable} == {"storage_key"}  # added by 0027


def test_0027_follows_0026_and_keeps_the_swa_file() -> None:
    migration = load("0027_swa_upload_files.py")
    assert migration.down_revision == load("0026_swa_uploads.py").revision
    assert len(migration.revision) <= 32


def test_0029_follows_0028_and_matches_the_weather_cache_model() -> None:
    from rag_backend.database.models import WeatherCache

    migration = load("0029_weather_cache.py")
    assert migration.down_revision == load("0028_project_creator_members.py").revision
    assert len(migration.revision) <= 32
    assert {c.name for c in WeatherCache.__table__.c} == {"location_key", "latitude", "longitude", "provider", "payload", "fetched_at"}
    assert not any(column.nullable for column in WeatherCache.__table__.c)


def test_0030_follows_0029_and_matches_the_stored_file_model() -> None:
    from rag_backend.database.models import StoredFile

    migration = load("0030_stored_files.py")
    assert migration.down_revision == load("0029_weather_cache.py").revision
    assert len(migration.revision) <= 32
    assert {c.name for c in StoredFile.__table__.c} == {"storage_key", "content", "size_bytes", "created_at"}
    assert not any(column.nullable for column in StoredFile.__table__.c)


def test_0030_is_the_only_head() -> None:
    revisions = {}
    for path in VERSIONS.glob("*.py"):
        module = load(path.name)
        revisions[module.revision] = module.down_revision
    heads = set(revisions) - set(revisions.values())
    assert heads == {"0030_stored_files"}
