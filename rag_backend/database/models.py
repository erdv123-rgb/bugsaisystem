import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from rag_backend.database.postgres import Base
from rag_backend.services.progress import STATUSES as PROGRESS_STATUSES
from rag_backend.services.roles import (
    ACTIVITY_SOURCES,
    ALERT_KINDS,
    ALL_ROLES,
    DSS_DOCUMENT_KINDS,
    DSS_DOCUMENT_STATUSES,
    LETTER_BODY_MAX,
    MEMO_NOTES_MAX,
    MEMO_TYPES,
    LETTER_CATEGORIES,
    LINE_LINK_ACTIONS,
    LINE_LINK_TYPES,
    LINE_MATCH_DECISIONS,
    LINE_MATCH_HINTS,
    LINE_MATCHING_STATUSES,
    LOGBOOK_STATUSES,
    NOTIFICATION_KINDS,
    PENDING,
    REVISION_STATUSES,
    STORED_DOCUMENT_TYPES,
    WORK_SETTINGS,
)

ROLE_CHECK_SQL = "role IN (" + ", ".join(f"'{role}'" for role in ALL_ROLES) + ")"

PROJECT_STATUS_CHECK_SQL = (
    "status IN ('planning', 'ongoing', 'on_hold', 'completed', 'cancelled')"
)

DOCUMENT_TYPE_CHECK_SQL = (
    "document_type IS NULL OR document_type IN ("
    + ", ".join(f"'{document_type}'" for document_type in STORED_DOCUMENT_TYPES)
    + ")"
)


class DocumentMetadata(Base):
    __tablename__ = "document_metadata"
    __table_args__ = (CheckConstraint(DOCUMENT_TYPE_CHECK_SQL, name="ck_document_metadata_document_type"),)

    file_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    # Username of the authenticated owner (see User.username).
    user_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    upload_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Project documents only (for example a PERT-CPM); NULL for documents uploaded to the
    # document Q&A workspace. A project with documents cannot be deleted.
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    document_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Where the original file is kept (relative to the document storage directory) and its
    # size. NULL for workspace documents, whose original file is not kept.
    storage_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("username", name="uq_users_username"),
        UniqueConstraint("email", name="uq_users_email"),
        UniqueConstraint("google_subject_id", name="uq_users_google_subject_id"),
        CheckConstraint(ROLE_CHECK_SQL, name="ck_users_role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Permanent account name. It is also the owner key of documents.
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    google_subject_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(
        String(32), nullable=False, default=PENDING, server_default=PENDING
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    # Wrong passwords in a row (reset by a successful sign-in or a lock), and the end of the
    # current lock (services/security.py). NULL: not locked.
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UserSession(Base):
    """A signed-in session (Stage 7). The session token carries its id; a request is accepted only
    while the row exists, has not expired and was not revoked (sign out, or "Log out" by an admin)."""

    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: _utcnow())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: _utcnow())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AuditLogEntry(Base):
    """One security-relevant event (Stage 7): who, when, from which IP, what, and on which target.
    Kept AUDIT_RETENTION_DAYS. actor is the username (or what was typed at a failed sign-in);
    NULL for the command-line tool."""

    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True, default=lambda: _utcnow())
    actor: Mapped[str | None] = mapped_column(String(320), nullable=True, index=True)
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("project_code", name="uq_projects_project_code"),
        CheckConstraint(
            PROJECT_STATUS_CHECK_SQL,
            name="ck_projects_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    location: Mapped[str] = mapped_column(String(500), nullable=False)

    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)

    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="planning",
        server_default="planning",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ProjectMember(Base):
    __tablename__ = "project_members"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "user_id",
            name="uq_project_members_project_user",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


ACTIVITY_WORK_SETTING_CHECK_SQL = (
    "work_setting IS NULL OR work_setting IN (" + ", ".join(f"'{value}'" for value in WORK_SETTINGS) + ")"
)
ACTIVITY_SOURCE_CHECK_SQL = "source IN (" + ", ".join(f"'{value}'" for value in ACTIVITY_SOURCES) + ")"


class ProjectActivity(Base):
    """One PERT-CPM activity of a project, imported by a manager from the item table of the
    contractor's PERT-CPM Excel/CSV file (the file stays unchanged).

    source tells where the planned dates came from: 'import_cpm' (CPM from the file's
    predecessors and durations), 'import_dates' (its Start/Finish columns) or 'import_bars' (its
    bar chart); 'manual' rows were typed in before the import existed. total_float is NULL when
    there are no dependencies (not available), and is_critical is then false. The whole list of
    a project is replaced in one transaction on every save.
    """

    __tablename__ = "project_activities"
    __table_args__ = (
        UniqueConstraint("project_id", "code", name="uq_project_activities_project_code"),
        CheckConstraint("duration_days >= 0", name="ck_project_activities_duration"),
        CheckConstraint(
            "(quantity IS NULL OR quantity >= 0) AND (unit_cost IS NULL OR unit_cost >= 0) AND (amount IS NULL OR amount >= 0)",
            name="ck_project_activities_costs",
        ),
        CheckConstraint(ACTIVITY_WORK_SETTING_CHECK_SQL, name="ck_project_activities_work_setting"),
        CheckConstraint(ACTIVITY_SOURCE_CHECK_SQL, name="ck_project_activities_source"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    item_no: Mapped[str | None] = mapped_column(String(50), nullable=True)
    work_group: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    # Codes of the activities that must finish first (finish-to-start, no lags).
    predecessors: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    unit: Mapped[str | None] = mapped_column(String(30), nullable=True)
    quantity: Mapped[float | None] = mapped_column(Numeric(16, 3, asdecimal=False), nullable=True)
    unit_cost: Mapped[float | None] = mapped_column(Numeric(16, 2, asdecimal=False), nullable=True)
    # Quantity x unit cost, or a lump sum when only the total is known.
    amount: Mapped[float | None] = mapped_column(Numeric(18, 2, asdecimal=False), nullable=True)
    work_setting: Mapped[str | None] = mapped_column(String(16), nullable=True)
    planned_start: Mapped[date] = mapped_column(Date, nullable=False)
    planned_finish: Mapped[date] = mapped_column(Date, nullable=False)
    # The parts of the bar in the PERT-CPM bar chart ([["2026-03-28", "2026-03-31"], ...]) when the
    # dates come from the bars (source 'import_bars'); NULL otherwise and for imports made before.
    bar_segments: Mapped[list | None] = mapped_column(JSON, nullable=True)
    total_float: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_critical: Mapped[bool] = mapped_column(Boolean, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="manual", server_default="manual")
    # Username of the contractor who saved the list (see User.username).
    entered_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ProjectSchedulePeriod(Base):
    """One period header of the bar chart in the imported PERT-CPM Excel file ("March 28, 2025
    -April 30, 2025"), with the dates it was read as. Saved and replaced together with the
    project's activities. A schedule without period headers has none: the progress sheet then
    uses calendar months from the project start."""

    __tablename__ = "project_schedule_periods"
    __table_args__ = (
        UniqueConstraint("project_id", "sort_order", name="uq_project_schedule_periods_order"),
        CheckConstraint("end_date >= start_date", name="ck_project_schedule_periods_dates"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)
    # The header as written in the file (a typo in it is kept; the dates are what it was read as).
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)


def _utcnow() -> datetime:
    # Set by the app (microseconds) so events created close together keep their order.
    return datetime.now(timezone.utc)


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{value}'" for value in values) + ")"


class PertCpmRevision(Base):
    """A revised PERT-CPM file uploaded by the project's contractor, and its review.

    The original baseline (the project's first PERT-CPM document) is never replaced: each
    revision is a separate stored file. A revision only counts as a plan change after a
    manager or site engineer reviews it and explicitly confirms the change is significant.
    """

    __tablename__ = "pert_cpm_revisions"
    __table_args__ = (
        UniqueConstraint("document_id", name="uq_pert_cpm_revisions_document"),
        UniqueConstraint("project_id", "revision_number", name="uq_pert_cpm_revisions_project_number"),
        CheckConstraint(_in_list("review_status", REVISION_STATUSES), name="ck_pert_cpm_revisions_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # The stored file (document_metadata row of type pert_cpm). Deleting the document
    # removes the revision and its alerts with it.
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("document_metadata.file_id", ondelete="CASCADE"), nullable=False
    )
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    # Typed by the uploader (a manager; contractors uploaded earlier revisions); the file itself is never read.
    change_summary: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    submitted_by: Mapped[str] = mapped_column(String(255), nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending_review", server_default="pending_review"
    )
    reviewed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(String(2000), nullable=True)


class ManagerAlert(Base):
    """An event shown in the managers' Alerts: a PERT-CPM file was uploaded, or a reviewed
    plan change was confirmed. dedupe_key makes each event alert once."""

    __tablename__ = "manager_alerts"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_manager_alerts_dedupe_key"),
        CheckConstraint(_in_list("kind", ALERT_KINDS), name="ck_manager_alerts_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("document_metadata.file_id", ondelete="CASCADE"), nullable=True
    )
    revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("pert_cpm_revisions.id", ondelete="CASCADE"), nullable=True
    )
    dedupe_key: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)


class ProjectLetter(Base):
    """A letter a manager sent to a contractor who is a member of the project. It is project
    history: when the recipient's account is deleted, recipient_id becomes NULL and the letter
    keeps the recipient's username."""

    __tablename__ = "project_letters"
    __table_args__ = (CheckConstraint(_in_list("category", LETTER_CATEGORIES), name="ck_project_letters_category"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    sender_username: Mapped[str] = mapped_column(String(255), nullable=False)
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL", name="fk_project_letters_recipient_id"), nullable=True, index=True
    )
    recipient_username: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(String(LETTER_BODY_MAX), nullable=False)
    # The PERT-CPM revision the letter is about, if any.
    revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("pert_cpm_revisions.id", ondelete="SET NULL"), nullable=True
    )
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)


class DssDocument(Base):
    """A document the DSS generated from the project's records (Stage 4: Daily Memorandum and
    Catch-up Plan Memorandum). It is generated in the background ("generating", then "draft" or
    "failed"), edited by the manager and sent to a contractor member as a project letter
    ("sent", read-only from then on). facts is the numbered facts the AI was given (with the
    records they came from); content is the structured result with each AI item's citations;
    cited_body is the generated text WITH the fact IDs. These three are kept for audit only and
    never shown: body is the clean letter text the manager previews, edits and sends."""

    __tablename__ = "dss_documents"
    __table_args__ = (
        CheckConstraint(_in_list("kind", DSS_DOCUMENT_KINDS), name="ck_dss_documents_kind"),
        CheckConstraint(_in_list("status", DSS_DOCUMENT_STATUSES), name="ck_dss_documents_status"),
        CheckConstraint(_in_list("memo_type", MEMO_TYPES), name="ck_dss_documents_memo_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # The Daily Memo's type (MEMO_TYPES); None for a Catch-up Plan.
    memo_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # The manager's notes (required for materials and quality, optional for safety and incident).
    notes: Mapped[str | None] = mapped_column(String(MEMO_NOTES_MAX), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="generating", server_default="generating")
    # The Daily Memorandum's date (a verified logbook's date); None for a Catch-up Plan.
    memo_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # The date the progress in the document is computed as of.
    as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL", name="fk_dss_documents_recipient_id"), nullable=True
    )
    recipient_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(200), nullable=True)
    body: Mapped[str | None] = mapped_column(String(LETTER_BODY_MAX), nullable=True)
    cited_body: Mapped[str | None] = mapped_column(String(LETTER_BODY_MAX), nullable=True)
    facts: Mapped[list | None] = mapped_column(JSON, nullable=True)
    content: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)
    sent_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    letter_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("project_letters.id", ondelete="SET NULL"), nullable=True
    )


class WeeklyReport(Base):
    """A generated Weekly Accomplishment Report (SD-ECO-ECO-009, Stage 6) of one Monday-Sunday
    week. content holds every value placed on the form as it was when generated (the project
    details too), so a saved report never changes; generating the week again adds a new row (the
    history)."""

    __tablename__ = "weekly_reports"
    __table_args__ = (CheckConstraint("war_no >= 1", name="ck_weekly_reports_war_no"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # The Monday and the Sunday of the reporting period.
    week_start: Mapped[date] = mapped_column(Date, nullable=False)
    week_end: Mapped[date] = mapped_column(Date, nullable=False)
    war_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)


class ContractChange(Base):
    """The project's contract changes as saved by a manager (Stage 6). Each save is a new row (the
    history); the latest applies to a Monthly Progress Report when it is generated.
    revised_contract_amount NULL means no change order; 0 days means none."""

    __tablename__ = "contract_changes"
    __table_args__ = (
        CheckConstraint("revised_contract_amount IS NULL OR revised_contract_amount >= 0", name="ck_contract_changes_amount"),
        CheckConstraint("suspension_days >= 0 AND extension_days >= 0", name="ck_contract_changes_days"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    revised_contract_amount: Mapped[float | None] = mapped_column(Numeric(18, 2, asdecimal=False), nullable=True)
    suspension_days: Mapped[int] = mapped_column(Integer, nullable=False)
    extension_days: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)


class MonthlyReport(Base):
    """A generated Monthly Progress Report (Stage 6) of one calendar month. content holds every
    value placed on the form as it was when generated; generating the month again adds a row."""

    __tablename__ = "monthly_reports"
    __table_args__ = (CheckConstraint("mpr_no >= 1", name="ck_monthly_reports_mpr_no"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # The first day of the month and the "Reporting period as of" date.
    month_start: Mapped[date] = mapped_column(Date, nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    mpr_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)


class SwaUpload(Base):
    """A Statement of Work Accomplished (SWA) the manager uploaded as an Excel file
    (services/swa_excel.py), as of its reporting date. content holds each item as read (quantities
    previous / this period / to date, the % done), the totals, the checks and what was detected in
    the sheet; the Excel file itself is stored (storage_key; null for uploads from before it was
    kept) so the manager can download it again. Progress takes the latest
    upload on or before a date as the official actual, and adds the approved site-log work after it."""

    __tablename__ = "swa_uploads"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # The SWA's "as of": the last day of its reporting period.
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # The original Excel file in DocumentStorage ("swa_upload/<id>.xlsx"); None: uploaded before files were kept.
    storage_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    # The SWA's total accomplishment to date (the printed, signed total; else computed from its quantities).
    actual_percent: Mapped[float] = mapped_column(Numeric(9, 4, asdecimal=False), nullable=False)
    uploaded_by: Mapped[str] = mapped_column(String(255), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)


NOTIFICATION_FIELDS_CHECK_SQL = (
    "(kind = 'letter' AND letter_id IS NOT NULL)"
    " OR (kind = 'progress_status' AND letter_id IS NULL AND project_id IS NOT NULL"
    " AND message IS NOT NULL AND progress_status IS NOT NULL)"
    " OR (kind = 'plan_change' AND letter_id IS NULL AND project_id IS NOT NULL"
    " AND message IS NOT NULL AND revision_id IS NOT NULL)"
)


class ContractorNotification(Base):
    """A notification for a contractor, with read/unread status: a manager's letter (one per
    letter), a change of a project's progress status (far ahead, ahead, behind, critical), or a
    PERT-CPM revision confirmed as a significant plan change (one per revision and contractor)."""

    __tablename__ = "contractor_notifications"
    __table_args__ = (
        UniqueConstraint("letter_id", name="uq_contractor_notifications_letter"),
        UniqueConstraint("revision_id", "recipient_id", name="uq_contractor_notifications_revision_recipient"),
        CheckConstraint(_in_list("kind", NOTIFICATION_KINDS), name="ck_contractor_notifications_kind"),
        CheckConstraint(NOTIFICATION_FIELDS_CHECK_SQL, name="ck_contractor_notifications_fields"),
        CheckConstraint(
            "progress_status IS NULL OR " + _in_list("progress_status", PROGRESS_STATUSES), name="ck_contractor_notifications_progress_status"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    recipient_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="letter", server_default="letter")
    letter_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("project_letters.id", ondelete="CASCADE"), nullable=True
    )
    # Progress status and plan change notices only (letters take the project from the letter).
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    # Plan change notices only: the revision confirmed as a significant plan change.
    revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("pert_cpm_revisions.id", ondelete="CASCADE"), nullable=True
    )
    progress_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProjectProgressStatus(Base):
    """The last progress status evaluated for a project (one row per project), so contractors
    are notified only when the status CHANGES, also across restarts."""

    __tablename__ = "project_progress_status"
    __table_args__ = (CheckConstraint(_in_list("status", PROGRESS_STATUSES), name="ck_project_progress_status_status"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    planned_percent: Mapped[float] = mapped_column(Numeric(6, 2, asdecimal=False), nullable=False)
    actual_percent: Mapped[float] = mapped_column(Numeric(6, 2, asdecimal=False), nullable=False)
    slippage: Mapped[float] = mapped_column(Numeric(7, 2, asdecimal=False), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now(), onupdate=_utcnow, nullable=False
    )


class DailyLogbook(Base):
    """One Daily Construction Logbook Sheet (SD-ECO-ECO-008) of a project, for one date.

    The site engineer uploads the handwritten scan; the LLM (Gemini) reads it into the form's
    fields, each value with a confidence (logbooks uploaded before migration 0009 were first
    transcribed by LlamaParse, kept in ocr_text). The original scan is kept unchanged
    (document_metadata row of type daily_logbook). extracted_data is the machine reading and
    is never changed; reviewed_data holds the site engineer's corrections. A logbook is monitoring data only once its status is "verified", and a
    verified logbook is never replaced or edited.
    """

    __tablename__ = "daily_logbooks"
    __table_args__ = (
        UniqueConstraint("project_id", "log_date", name="uq_daily_logbooks_project_date"),
        UniqueConstraint("document_id", name="uq_daily_logbooks_document"),
        CheckConstraint(_in_list("status", LOGBOOK_STATUSES), name="ck_daily_logbooks_status"),
        CheckConstraint(_in_list("matching_status", LINE_MATCHING_STATUSES), name="ck_daily_logbooks_matching_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # Entered by the site engineer at upload; the date read from the scan is only compared with it.
    log_date: Mapped[date] = mapped_column(Date, nullable=False)
    cl_no: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # The stored original scan. RESTRICT: the scan is removed only together with its logbook.
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("document_metadata.file_id", ondelete="RESTRICT"), nullable=False
    )
    # The LlamaParse transcription of logbooks read before migration 0009; None since then.
    ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # LogbookData shape (src/lib/forms/form-data.ts): every value is {value, confidence}.
    extracted_data: Mapped[dict] = mapped_column(JSON, nullable=False)
    reviewed_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Problems found when the model's answer was checked (dropped or flagged values).
    extraction_issues: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    extraction_model: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="needs_review", server_default="needs_review")
    uploaded_by: Mapped[str] = mapped_column(String(255), nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now(), onupdate=_utcnow, nullable=False
    )
    # The AI matching of the verified lines, run in the background (migrations 0016, 0017). Not
    # part of the logbook's values: changing it never changes updated_at. matching_error is the
    # plain-language reason of the last failure; matching_failed_lines the [category, line index]
    # of the lines whose batch failed ("Match again" redoes only those). matching_heartbeat_at is
    # the start or the last finished batch of a run (a run is stale when it is too old).
    matching_status: Mapped[str] = mapped_column(String(16), nullable=False, default="idle", server_default="idle")
    matching_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    matching_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    matching_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    matching_failed_lines: Mapped[list | None] = mapped_column(JSON, nullable=True)
    matching_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


LINE_LINK_FIELDS_CHECK_SQL = (
    "(link_type = 'activity' AND activity_code IS NOT NULL AND (quantity IS NULL OR percent IS NULL))"
    " OR (link_type = 'not_activity' AND activity_code IS NULL AND quantity IS NULL AND percent IS NULL)"
)
LINE_LINK_CHECKS = (
    CheckConstraint(_in_list("link_type", LINE_LINK_TYPES), name="ck_logbook_line_links_type"),
    CheckConstraint("line_index >= 0", name="ck_logbook_line_links_line_index"),
    CheckConstraint("quantity IS NULL OR quantity >= 0", name="ck_logbook_line_links_quantity"),
    CheckConstraint("percent IS NULL OR (percent >= 0 AND percent <= 100)", name="ck_logbook_line_links_percent"),
    # An activity link has a code and may carry the quantity done (or, on links saved before, a
    # percent), never both. A line that is not a PERT-CPM activity has none of them.
    CheckConstraint(LINE_LINK_FIELDS_CHECK_SQL, name="ck_logbook_line_links_fields"),
    CheckConstraint("completed = false OR link_type = 'activity'", name="ck_logbook_line_links_completed"),
)


class LogbookLineLink(Base):
    """One activity line of a VERIFIED Daily Logbook, linked to a PERT-CPM activity: the site
    engineer's approved match (actual progress). Each logbook date with an approved match is a
    work day of that activity (services/progress.py), measured when the site engineer entered the
    quantity done (quantity, in the activity's unit), else estimated from the work day.

    The logbook itself is never changed: the line is identified by its category and its index
    in the verified values, and its text is kept as it was. The activity is referenced by its
    CODE, not by the project_activities row, because a schedule save replaces those rows;
    progress for a code that is no longer in the PERT-CPM is kept and reported, never deleted.
    """

    __tablename__ = "logbook_line_links"
    __table_args__ = (
        UniqueConstraint("logbook_id", "category", "line_index", name="uq_logbook_line_links_line"),
        *LINE_LINK_CHECKS,
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    logbook_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("daily_logbooks.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    line_index: Mapped[int] = mapped_column(Integer, nullable=False)
    line_text: Mapped[str] = mapped_column(String(500), nullable=False)
    link_type: Mapped[str] = mapped_column(String(16), nullable=False)
    activity_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The logbook's date (copied, so progress can be summed by date without the logbook).
    log_date: Mapped[date] = mapped_column(Date, nullable=False)
    # The quantity done that day in the activity's unit (unit), entered by the site engineer when
    # approving the line: measured progress. percent: typed on links saved before (also counted).
    quantity: Mapped[float | None] = mapped_column(Numeric(16, 3, asdecimal=False), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(30), nullable=True)
    percent: Mapped[float | None] = mapped_column(Numeric(6, 3, asdecimal=False), nullable=True)
    # The line says the activity was completed, and the site engineer approved it: the activity
    # counts as 100% from this date.
    completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    entered_by: Mapped[str] = mapped_column(String(255), nullable=False)
    entered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now(), onupdate=_utcnow, nullable=False
    )


class LogbookLineLinkHistory(Base):
    """Who created, changed or removed a line link and when, with the values before and after.
    Kept when the link itself is removed (no foreign key to the link)."""

    __tablename__ = "logbook_line_link_history"
    __table_args__ = (CheckConstraint(_in_list("action", LINE_LINK_ACTIONS), name="ck_logbook_line_link_history_action"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    logbook_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("daily_logbooks.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    link_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    line_index: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    changed_by: Mapped[str] = mapped_column(String(255), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)


class LogbookLineMatch(Base):
    """The AI's match of one activity line of a VERIFIED logbook to a PERT-CPM activity
    (services/logbook_matching.py), and the site engineer's decision on it.

    Only a proposal: nothing counts until the site engineer approves it (or chooses another
    activity), which saves a LogbookLineLink. activity_code is None when the model found no
    matching activity. The decision records what the site engineer did with the proposal.
    """

    __tablename__ = "logbook_line_matches"
    __table_args__ = (
        UniqueConstraint("logbook_id", "category", "line_index", name="uq_logbook_line_matches_line"),
        CheckConstraint("line_index >= 0", name="ck_logbook_line_matches_line_index"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_logbook_line_matches_confidence"),
        CheckConstraint("status_hint IS NULL OR " + _in_list("status_hint", LINE_MATCH_HINTS), name="ck_logbook_line_matches_hint"),
        CheckConstraint(_in_list("decision", LINE_MATCH_DECISIONS), name="ck_logbook_line_matches_decision"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    logbook_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("daily_logbooks.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    line_index: Mapped[int] = mapped_column(Integer, nullable=False)
    line_text: Mapped[str] = mapped_column(String(500), nullable=False)
    activity_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The model's self-rated confidence, not a measured accuracy.
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    status_hint: Mapped[str | None] = mapped_column(String(16), nullable=True)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", server_default="pending")
    decided_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WeatherCache(Base):
    """The last forecast fetched for a place (services/weather_cache.py), so a restart or a failed
    refresh still has one to show. Not project data: every project at the same place (latitude and
    longitude rounded to 2 decimals) shares the row; payload is the normalized forecast."""

    __tablename__ = "weather_cache"

    location_key: Mapped[str] = mapped_column(String(32), primary_key=True)  # e.g. "8.96,125.6"
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)  # "open-meteo" or "met-norway"
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class StoredFile(Base):
    """The bytes of an uploaded original file (services/document_storage.py): PERT-CPM files, logbook
    scans and SWA Excel files, by the storage_key their own row holds ("daily_logbook/<id>.pdf").
    Kept in the database so they survive restarts and redeploys of a server without a lasting disk."""

    __tablename__ = "stored_files"

    storage_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False)
