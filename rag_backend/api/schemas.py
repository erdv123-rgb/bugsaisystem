import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from rag_backend.services.auth_service import (
    EMAIL_MAX_LENGTH,
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    normalize_login_identifier,
)

# Must match rag_backend.services.roles.ALL_ROLES (checked by a test).
RoleName = Literal["pending", "admin", "site_engineer", "contractor", "manager"]

# Must match the ck_projects_status check constraint (models.py and migration 0004).
ProjectStatus = Literal["planning", "ongoing", "on_hold", "completed", "cancelled"]


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # An email address or a username.
    username: str = Field(max_length=EMAIL_MAX_LENGTH)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)

    @field_validator("username")
    @classmethod
    def _valid_identifier(cls, value: str) -> str:
        return normalize_login_identifier(value)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    username: str
    role: RoleName


class CurrentUserResponse(BaseModel):
    username: str
    role: RoleName
    name: str | None = None


class AuthProvidersResponse(BaseModel):
    password: bool
    google: bool


class GoogleStartResponse(BaseModel):
    authorization_url: str
    transaction: str


class GoogleCallbackRequest(BaseModel):
    # Only the one-time code, the returned state and the signed transaction are accepted.
    # Identity (sub, email) and role can never be supplied by the client.
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=4096)
    state: str = Field(min_length=1, max_length=512)
    transaction: str = Field(min_length=1, max_length=4096)


class PasswordSetupRequiredResponse(BaseModel):
    """Google verified the user, but the account has no password yet: no session is
    issued until the user creates a password for this system."""

    setup_required: Literal[True] = True
    setup_token: str
    expires_in: int
    username: str
    email: str | None


class PasswordSetupInfoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    setup_token: str = Field(min_length=1, max_length=4096)


class PasswordSetupInfoResponse(BaseModel):
    username: str
    email: str | None


class PasswordSetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    setup_token: str = Field(min_length=1, max_length=4096)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
    password_confirmation: str = Field(max_length=MAX_PASSWORD_LENGTH)

    @model_validator(mode="after")
    def _passwords_match(self) -> "PasswordSetupRequest":
        if self.password != self.password_confirmation:
            raise ValueError("The passwords do not match.")
        return self


# --- The signed-in user's own profile (GET/PATCH /auth/profile, POST /auth/change-password) ---------

DISPLAY_NAME_MAX_LENGTH = 100


class ProfileResponse(BaseModel):
    username: str
    name: str | None
    email: str | None
    role: RoleName
    has_password: bool
    google_linked: bool
    created_at: datetime | None
    # The latest sign-in other than the one of this session (from the audit log), if any.
    last_login_at: datetime | None


class ProfileUpdate(BaseModel):
    """Only the display name; the username, email and role are never changed here."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=DISPLAY_NAME_MAX_LENGTH * 4)

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        name = " ".join(value.split())  # trimmed, inner runs of spaces collapsed
        if not name:
            raise ValueError("Enter your name.")
        if len(name) > DISPLAY_NAME_MAX_LENGTH:
            raise ValueError(f"Names can be at most {DISPLAY_NAME_MAX_LENGTH} characters.")
        if any(ord(character) < 32 or ord(character) == 127 for character in name):
            raise ValueError("The name contains characters that are not allowed.")
        return name


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
    new_password_confirmation: str = Field(max_length=MAX_PASSWORD_LENGTH)

    @model_validator(mode="after")
    def _passwords_match(self) -> "ChangePasswordRequest":
        if self.new_password != self.new_password_confirmation:
            raise ValueError("The new passwords do not match.")
        if self.new_password == self.current_password:
            raise ValueError("The new password must be different from the current one.")
        return self


class AdminUserSummary(BaseModel):
    username: str
    email: str | None
    name: str | None
    role: RoleName
    is_active: bool
    has_password: bool
    google_linked: bool
    created_at: datetime


class AdminOverview(BaseModel):
    users_total: int
    users_by_role: dict[str, int]
    pending_users: int
    inactive_users: int
    vector_store: Literal["ok", "unavailable"]


class DashboardResponse(BaseModel):
    dashboard: str
    username: str
    role: RoleName
    name: str | None = None
    # Only on the admin dashboard.
    admin: AdminOverview | None = None


class AdminUserDeleteRequest(BaseModel):
    """Deleting an account is confirmed by typing its username exactly."""

    model_config = ConfigDict(extra="forbid")

    confirm_username: str = Field(min_length=1, max_length=255)


class DeletedUserResponse(BaseModel):
    username: str
    # memberships, notifications, letters_kept (letters to the user, kept with their username)
    counts: dict[str, int]


# --- Security panel (admin only, Stage 7) ---------------------------------------------------


class AuditLogEntryResponse(BaseModel):
    id: str
    created_at: datetime
    actor: str | None
    actor_role: str | None
    ip_address: str | None
    action: str
    target_type: str | None
    target_id: str | None
    details: dict | None


class AuditLogPageResponse(BaseModel):
    entries: list[AuditLogEntryResponse]
    total: int
    page: int
    page_size: int
    actions: list[str]  # every action that can be filtered on


class FailedLoginCount(BaseModel):
    value: str | None  # the account (as typed) or the IP address
    attempts: int
    latest: datetime


class FailedLoginsResponse(BaseModel):
    hours: int
    recent: list[AuditLogEntryResponse]
    by_account: list[FailedLoginCount]
    by_ip: list[FailedLoginCount]


class LockedAccountResponse(BaseModel):
    username: str
    role: RoleName
    locked_until: datetime
    seconds_left: int


class ActiveSessionResponse(BaseModel):
    id: str
    username: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    ip_address: str | None
    user_agent: str | None
    current: bool  # the admin's own session (ended with Sign out, not here)


class AdminUserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: RoleName | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _at_least_one_change(self) -> "AdminUserUpdate":
        if self.role is None and self.is_active is None:
            raise ValueError("Provide a role or is_active to change.")
        return self


class CreateProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Surrounding whitespace is removed; a value that is empty afterwards is rejected.
    project_code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    start_date: date
    end_date: date
    status: ProjectStatus = "planning"

    @model_validator(mode="after")
    def _end_not_before_start(self) -> "CreateProjectRequest":
        if self.end_date < self.start_date:
            raise ValueError("The end date cannot be before the start date.")
        return self


class ProjectResponse(BaseModel):
    id: str
    project_code: str
    name: str
    location: str
    latitude: float | None
    longitude: float | None
    start_date: date
    end_date: date
    status: ProjectStatus
    created_at: datetime
    updated_at: datetime


class AddProjectMemberRequest(BaseModel):
    # Only the user to add. The project comes from the URL; the role from the database.
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID


class ProjectMemberResponse(BaseModel):
    """A project member's public account details (never password or Google fields)."""

    user_id: str
    username: str
    name: str | None
    email: str | None
    role: RoleName
    assigned_at: datetime


class RemovedProjectMemberResponse(BaseModel):
    project_id: str
    user_id: str


ProjectDocumentType = Literal["pert_cpm"]


class ScheduleAutoImportResponse(BaseModel):
    """The schedule read from a PERT-CPM baseline when it was uploaded: saved, or why not (the
    upload itself is kept either way; Schedule setup imports it then)."""

    saved: bool
    activities: int
    problem: str | None


class ProjectDocumentResponse(BaseModel):
    """A project document whose original file was stored unchanged. A PERT-CPM baseline's
    schedule is read from it (schedule_import); it is not indexed."""

    file_id: str
    filename: str
    project_id: str
    project_code: str
    project_name: str
    document_type: ProjectDocumentType
    size_bytes: int
    uploaded_by: str
    upload_date: datetime
    schedule_import: ScheduleAutoImportResponse | None = None


class AssignableUserResponse(BaseModel):
    """A user who may be added to a project (active, has a role, not yet a member)."""

    user_id: str
    username: str
    name: str | None
    email: str | None
    role: RoleName


class PertCpmBaseline(BaseModel):
    """The project's PERT-CPM baseline: the contractor's original file, stored unchanged."""

    file_id: str
    filename: str
    content_type: str
    size_bytes: int
    uploaded_by: str
    upload_date: datetime


class ProjectDetailResponse(ProjectResponse):
    pert_cpm: PertCpmBaseline | None
    schedule_import: ScheduleAutoImportResponse | None = None  # only when the project was created with its PERT-CPM


class UpdateProjectLocationRequest(BaseModel):
    """A project's map location, chosen by an authorized user (never the device location)."""

    model_config = ConfigDict(extra="forbid")

    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)


class GeocodePlace(BaseModel):
    display_name: str
    latitude: float
    longitude: float


class GeocodeResponse(BaseModel):
    """Address search suggestions. Nothing is saved until the user confirms a location."""

    query: str
    results: list[GeocodePlace]


class CurrentWeatherResponse(BaseModel):
    time: str
    temperature: float
    weather_code: int | None
    relative_humidity: float | None
    precipitation: float | None
    wind_speed: float | None


class DailyForecastResponse(BaseModel):
    date: str
    weather_code: int | None
    temperature_max: float
    temperature_min: float
    precipitation_sum: float | None
    precipitation_probability_max: float | None
    wind_speed_max: float | None


class WeatherAdvisoryResponse(BaseModel):
    date: str
    kind: str
    title: str
    detail: str


class ActivityAtRiskResponse(BaseModel):
    """An imported PERT-CPM activity planned on a day with a weather note (outdoor, mixed, likely
    outdoor from its description, or critical). Decision support only."""

    date: str
    code: str
    description: str
    setting: Literal["outdoor", "mixed", "likely-outdoor", "indoor", "not-set"]
    is_critical: bool
    risks: list[str]
    reason: str


class WeatherUnitsResponse(BaseModel):
    temperature: str
    precipitation: str
    precipitation_probability: str
    wind_speed: str


class ProjectWeatherResponse(BaseModel):
    """The 7-day forecast at the project's stored coordinates.

    status "no-coordinates": the project has no location, so the weather service was not called.
    advisories is null for roles that are not shown weather notes.
    """

    status: Literal["ok", "no-coordinates"]
    latitude: float | None = None
    longitude: float | None = None
    timezone: str | None = None
    units: WeatherUnitsResponse | None = None
    current: CurrentWeatherResponse | None = None
    daily: list[DailyForecastResponse] = []
    advisories: list[WeatherAdvisoryResponse] | None = None
    # With the notes only: activities planned on their days, and whether a schedule is imported at all.
    activities_at_risk: list[ActivityAtRiskResponse] | None = None
    has_schedule: bool | None = None
    missing_project_data: list[str] = []
    # Project weather only: when the forecast was fetched, and stale=True when the latest refresh
    # failed and this is the last forecast fetched for the place.
    fetched_at: datetime | None = None
    stale: bool = False
    # Who gave the forecast: Open-Meteo, or MET Norway when Open-Meteo failed (both CC BY 4.0).
    provider: Literal["open-meteo", "met-norway"] = "open-meteo"
    source: str = "Open-Meteo.com (CC BY 4.0)"


# Activities are never typed in through the API: PUT /projects/{id}/activities only saves the
# schedule imported from the PERT-CPM Excel/CSV file (see ScheduleImportResponse).
WorkSetting = Literal["outdoor", "indoor", "mixed"]


ScheduleBasis = Literal["dependencies", "dates", "bar_chart"]


class ImportedActivityResponse(BaseModel):
    """One activity of the imported schedule, exactly as Save stores it (a preview; nothing is saved)."""

    row_number: int
    code: str
    item_no: str | None
    work_group: str | None
    description: str
    unit: str | None
    quantity: float | None
    unit_cost: float | None
    amount: float | None
    weight_percent: float | None
    duration_days: int
    predecessors: list[str]
    work_setting: WorkSetting | None
    planned_start: date
    planned_finish: date
    total_float: int | None
    is_critical: bool
    warnings: list[str]


class SkippedImportRowResponse(BaseModel):
    row_number: int
    reason: str
    text: str


class ScheduleImportResponse(BaseModel):
    """The schedule read from a PERT-CPM .xlsx/.csv file, exactly as Save would store it. Only a
    preview: nothing is saved until the manager saves it with this import_hash."""

    source: Literal["baseline", "upload"]
    filename: str
    # SHA-256 of the file: Save re-reads the same file and refuses a different one.
    import_hash: str
    sheet: str | None
    header_row: int
    columns: list[str]
    basis: ScheduleBasis
    activities: list[ImportedActivityResponse]
    renamed_codes: list[str]
    ambiguous_predecessors: list[str]
    # None when the schedule has no dependencies (dates from columns or the bar chart).
    critical_path: list[str] | None
    planned_start: date
    planned_finish: date
    project_end_date: date
    days_beyond_end: int
    skipped: list[SkippedImportRowResponse]
    warnings: list[str]


class EditActivityRequest(BaseModel):
    """One activity of the schedule the manager edited on Schedule setup. The planned dates are
    used only when the schedule's dates do not come from CPM (services/schedule_edit.py)."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=20)
    item_no: str | None = Field(default=None, max_length=50)
    work_group: str | None = Field(default=None, max_length=255)
    description: str = Field(min_length=1, max_length=500)
    unit: str | None = Field(default=None, max_length=30)
    quantity: float | None = Field(default=None, ge=0, le=1e12)
    unit_cost: float | None = Field(default=None, ge=0, le=1e13)
    amount: float | None = Field(default=None, ge=0, le=1e15)
    duration_days: int = Field(ge=0, le=10000)
    predecessors: list[str] = Field(default_factory=list, max_length=200)
    work_setting: WorkSetting | None = None
    planned_start: date | None = None
    planned_finish: date | None = None


class EditActivitiesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activities: list[EditActivityRequest] = Field(min_length=1, max_length=2000)


class ProjectActivityResponse(BaseModel):
    code: str
    item_no: str | None
    work_group: str | None
    description: str
    duration_days: int
    predecessors: list[str]
    unit: str | None
    quantity: float | None
    unit_cost: float | None
    amount: float | None
    work_setting: WorkSetting | None
    # From the imported file: CPM from its predecessors, its Start/Finish columns or its bar chart.
    planned_start: date
    planned_finish: date
    total_float: int | None  # None: no dependencies, so float is not available
    is_critical: bool


class ActivityScheduleSummaryResponse(BaseModel):
    activity_count: int
    project_duration_days: int
    planned_start: date | None
    planned_finish: date | None
    project_end_date: date
    exceeds_end_date: bool
    days_beyond_end: int
    critical_path: list[str] | None  # None: not available (no dependencies)
    total_amount: float | None
    activities_with_cost: int


class ProjectActivitiesResponse(BaseModel):
    """A project's PERT-CPM activities. source: 'import_cpm', 'import_dates' or 'import_bars' (how the
    imported schedule got its dates), 'manual' for a schedule typed in before the import existed,
    None while there are no activities."""

    project_id: str
    source: Literal["manual", "import_cpm", "import_dates", "import_bars"] | None = None
    has_pert_cpm_file: bool
    entered_by: str | None
    saved_at: datetime | None
    activities: list[ProjectActivityResponse]
    summary: ActivityScheduleSummaryResponse | None


RevisionStatus = Literal["pending_review", "confirmed_significant", "not_significant"]
# Stored PERT-CPM alerts, and the current-condition alerts worked out on each load (never stored).
AlertKind = Literal["pert_cpm_uploaded", "plan_change_confirmed", "slippage_behind", "slippage_critical", "weather_storm", "weather_heat"]
# New letters are only the memoranda (daily_memorandum, catch_up_plan); the first three are the
# manual letters sent before Stage 4, still listed and shown to their contractor.
LetterCategory = Literal["plan_change", "project_concern", "other", "daily_memorandum", "catch_up_plan"]


class PertCpmRevisionResponse(BaseModel):
    """A revised PERT-CPM file and its review. change_summary is typed by the contractor."""

    id: str
    revision_number: int
    file_id: str
    filename: str
    content_type: str
    size_bytes: int
    change_summary: str | None
    submitted_by: str
    submitted_at: datetime
    review_status: RevisionStatus
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_note: str | None


class ReviewRevisionRequest(BaseModel):
    """An explicit review decision; a plan change is only confirmed by this action."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["confirmed_significant", "not_significant"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class AlertSourceResponse(BaseModel):
    file_id: str | None
    filename: str | None
    revision_id: str | None
    revision_number: int | None


class SlippageAlertResponse(BaseModel):
    """The progress card's figures as of today (Manila). The actual is the latest uploaded SWA's
    (latest_swa_date; None: no SWA yet), held until the next SWA; the logbooks are site records."""

    as_of: date
    planned_percent: float
    actual_percent: float
    slippage: float
    latest_verified_date: date | None
    verified_logbooks: int
    latest_swa_date: date | None = None


class WeatherAlertResponse(BaseModel):
    forecast_date: str
    conditions: list[str]
    weather_code: int | None
    temperature_max: float
    apparent_temperature_max: float | None
    precipitation_sum: float | None
    wind_speed_max: float | None
    wind_gusts_max: float | None
    # Outdoor or critical activities planned that day (as in Weather Recommendations).
    activities: list[ActivityAtRiskResponse]
    has_schedule: bool
    fetched_at: datetime
    stale: bool  # the latest fetch failed: this is the last forecast fetched


class ManagerAlertResponse(BaseModel):
    id: str
    kind: AlertKind
    title: str
    project_id: str
    project_name: str
    project_code: str
    event_date: datetime
    source: AlertSourceResponse
    status: str
    detail: str | None
    actor: str | None
    slippage: SlippageAlertResponse | None = None
    weather: WeatherAlertResponse | None = None


class WeatherUnavailableResponse(BaseModel):
    project_id: str
    project_name: str
    project_code: str


class AlertsResponse(BaseModel):
    """The Alerts of the main dashboard. weather_unavailable lists the projects whose forecast
    could not be loaded (their other alerts are still listed)."""

    alerts: list[ManagerAlertResponse]
    weather_unavailable: list[WeatherUnavailableResponse] = []


class ProjectLetterResponse(BaseModel):
    id: str
    project_id: str
    sender: str
    recipient_id: str | None  # None once the recipient's account was deleted
    recipient_username: str
    recipient_name: str | None
    recipient_deleted: bool = False
    category: LetterCategory
    subject: str
    body: str
    revision_number: int | None
    sent_at: datetime
    read_at: datetime | None


class NotificationLetterResponse(BaseModel):
    id: str
    project_id: str
    project_name: str
    project_code: str
    sender: str
    category: LetterCategory
    subject: str
    body: str
    revision_number: int | None
    sent_at: datetime


ProgressStatusName = Literal["far_ahead", "ahead", "on_track", "behind", "critical"]


class NotificationProgressResponse(BaseModel):
    """A change of the project's progress status (far ahead, ahead, behind or critical)."""

    project_id: str
    project_name: str
    project_code: str
    status: ProgressStatusName
    message: str


class NotificationPlanChangeResponse(BaseModel):
    """A PERT-CPM revision confirmed as a significant plan change."""

    project_id: str
    project_name: str
    project_code: str
    revision_id: str
    revision_number: int
    reviewed_by: str | None
    message: str


class ContractorNotificationResponse(BaseModel):
    """A letter from a manager (letter set), a progress status notice (progress set) or a
    confirmed plan change (plan_change set)."""

    id: str
    kind: Literal["letter", "progress_status", "plan_change"]
    read: bool
    read_at: datetime | None
    created_at: datetime
    letter: NotificationLetterResponse | None
    progress: NotificationProgressResponse | None = None
    plan_change: NotificationPlanChangeResponse | None = None


class ContractorNotificationsResponse(BaseModel):
    unread_count: int
    notifications: list[ContractorNotificationResponse]


DssDocumentKind = Literal["daily_memorandum", "catch_up_plan"]
DssDocumentStatus = Literal["generating", "failed", "draft", "sent"]
MemoType = Literal[
    "site_report", "manpower", "equipment", "materials", "safety", "weather", "site_instruction", "quality", "incident"
]


class CreateDssDocumentRequest(BaseModel):
    """Generate a Daily Memo (its type, for a date with a verified logbook) or a Catch-up Plan
    Memorandum. notes are the manager's (required for materials and quality, optional for safety
    and incident, ignored otherwise). The recipient (a contractor member) may be chosen later,
    before sending."""

    model_config = ConfigDict(extra="forbid")

    kind: DssDocumentKind
    memo_type: MemoType | None = None
    memo_date: date | None = None
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None
    recipient_id: uuid.UUID | None = None


class UpdateDssDocumentRequest(BaseModel):
    """The manager's edits of a draft (only the fields sent are changed)."""

    model_config = ConfigDict(extra="forbid")

    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=18000)] | None = None
    recipient_id: uuid.UUID | None = None


class SendDssDocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_id: uuid.UUID | None = None


class DssDocumentResponse(BaseModel):
    """A DSS document, as the letter only. title is the memo type's (or the Catch-up Plan's);
    header is the memorandum header for the current recipient; body is the clean text the
    manager edits; letter is header and text as the contractor receives them (the letter as
    sent, or a draft's preview); read_at is when the contractor opened the sent letter. The facts,
    the text with its fact IDs and the check are never returned (kept for audit). Decision
    support only: nothing is changed in the schedule, progress or any other record."""

    id: str
    project_id: str
    kind: DssDocumentKind
    title: str
    memo_type: MemoType | None = None
    notes: str | None = None
    status: DssDocumentStatus
    error: str | None
    memo_date: date | None
    as_of: date | None
    recipient_id: str | None
    recipient_username: str | None
    recipient_name: str | None
    subject: str | None
    header: str | None
    body: str | None
    letter: str | None
    model: str | None
    created_by: str
    created_at: datetime
    updated_by: str
    updated_at: datetime
    generated_at: datetime | None
    sent_by: str | None
    sent_at: datetime | None
    letter_id: str | None
    read_at: datetime | None = None
    can_edit: bool


class CreateWeeklyReportRequest(BaseModel):
    """Generate the Weekly Accomplishment Report of the week starting on this Monday."""

    model_config = ConfigDict(extra="forbid")

    week_start: date


class WeeklyReportWeekResponse(BaseModel):
    """A Monday-Sunday week with verified logbooks, which a manager may report."""

    week_start: date
    week_end: date
    war_no: int
    logbook_days: int


class WeeklyReportSummaryResponse(BaseModel):
    id: str
    project_id: str
    week_start: date
    week_end: date
    war_no: int
    created_by: str
    created_at: datetime


class WeeklyReportResponse(WeeklyReportSummaryResponse):
    """A saved report with every value placed on the form (services/weekly_reports.py), as it
    was when generated."""

    content: dict


class ContractChangeRequest(BaseModel):
    """The contract values the manager enters on a Monthly Progress Report's statement, as they now
    stand: the revised contract amount (None: the original amount, no change order), the
    suspension days and the approved time extensions in days (0: none)."""

    model_config = ConfigDict(extra="forbid")

    revised_contract_amount: Annotated[float, Field(ge=0, le=1e15)] | None = None
    suspension_days: Annotated[int, Field(ge=0, le=36500)] = 0
    extension_days: Annotated[int, Field(ge=0, le=36500)] = 0


class CreateMonthlyReportRequest(BaseModel):
    """Generate the Monthly Progress Report of the month starting on this first day."""

    model_config = ConfigDict(extra="forbid")

    month_start: date


class MonthlyReportMonthResponse(BaseModel):
    """A calendar month with verified logbooks, which a manager may report."""

    month_start: date
    as_of: date
    mpr_no: int
    logbook_days: int


class MonthlyReportSummaryResponse(BaseModel):
    id: str
    project_id: str
    month_start: date
    as_of: date
    mpr_no: int
    created_by: str
    created_at: datetime


class MonthlyReportResponse(MonthlyReportSummaryResponse):
    """A saved report with every value placed on the three pages (services/monthly_reports.py),
    as it was when generated."""

    content: dict


LogbookStatus = Literal["needs_review", "verified"]


class LogbookFileResponse(BaseModel):
    """The stored original scan of a Daily Logbook (unchanged)."""

    file_id: str
    filename: str
    content_type: str
    size_bytes: int


class DailyLogbookSummaryResponse(BaseModel):
    id: str
    project_id: str
    log_date: date
    cl_no: str | None
    status: LogbookStatus
    # Values still below the review threshold (0 once verified).
    values_to_review: int
    uploaded_by: str
    uploaded_at: datetime
    verified_by: str | None
    verified_at: datetime | None
    file: LogbookFileResponse


class DailyLogbookResponse(DailyLogbookSummaryResponse):
    """One logbook. data is the current values (the reviewed ones once saved, otherwise the
    extraction); extracted is the machine reading as it was produced and is never changed."""

    data: dict
    extracted: dict
    # Only for logbooks read before the scan was sent to the model directly (migration 0009).
    ocr_text: str | None
    extraction_issues: list[str]
    extraction_model: str
    reviewed_by: str | None
    updated_at: datetime
    review_threshold: float
    # After verifying: whether the AI matching of the activity lines to the PERT-CPM was started in
    # the background ("started"; the page follows matching_status on .../links) or had nothing to match.
    line_matching: Literal["started", "not_needed"] | None = None


class SaveLogbookReviewRequest(BaseModel):
    """The site engineer's reviewed values (LogbookData shape; checked strictly by the backend)."""

    model_config = ConfigDict(extra="forbid")

    data: dict


class DeletedLogbookResponse(BaseModel):
    deleted: str


class ProjectDeletionSummaryResponse(BaseModel):
    """What deleting the project removes (shown in the manager's confirmation dialog)."""

    project_id: str
    project_code: str
    project_name: str
    # Rows per kind: members, activities, PERT-CPM revisions, documents, daily logbooks, logbook
    # links, logbook link history, alerts, letters, notifications, progress status.
    counts: dict[str, int]


class DeletedProjectResponse(BaseModel):
    deleted: str
    project_code: str
    counts: dict[str, int]


# --- Actual progress (Stage 2) ------------------------------------------------------------------

LineLinkType = Literal["activity", "not_activity"]
LineMatchHint = Literal["started", "ongoing", "completed"]  # roles.LINE_MATCH_HINTS
LineMatchDecision = Literal["pending", "approved", "changed", "rejected", "not_activity"]  # roles.LINE_MATCH_DECISIONS


class LineLinkResponse(BaseModel):
    """The site engineer's approved match of a line: its logbook date is a work day of the activity."""

    id: str
    link_type: LineLinkType
    activity_code: str | None
    # The line says the activity was completed, and that was approved (100% from this date).
    completed: bool
    # The code is no longer in the PERT-CPM (the work day is kept, not counted).
    activity_missing: bool
    # The quantity done that day (in unit, the activity's PERT-CPM unit); None: estimated.
    quantity: float | None = None
    unit: str | None = None
    entered_by: str
    entered_at: datetime
    updated_by: str
    updated_at: datetime


class LineMatchResponse(BaseModel):
    """The AI's proposal for a line (only a proposal until the site engineer approves it)."""

    activity_code: str | None
    confidence: float
    reason: str
    status_hint: LineMatchHint | None
    # "proposed" (confidence >= the threshold), "needs_review" (below it) or "unmatched" (no activity).
    category: Literal["proposed", "needs_review", "unmatched"]
    decision: LineMatchDecision
    decided_by: str | None
    model: str


class LogbookLineResponse(BaseModel):
    """One activity line of the verified logbook, with the AI's match and the approved link
    (None = not matched yet / not linked)."""

    category: str
    line_index: int
    text: str
    # The line's own text says the activity was completed: an approved link may mark it completed.
    states_completion: bool
    match: LineMatchResponse | None
    link: LineLinkResponse | None
    # The last matching failed for this line's batch ("Match again" redoes only these lines).
    match_failed: bool = False


class LinkableActivityResponse(BaseModel):
    code: str
    description: str
    work_group: str | None
    planned_start: date
    planned_finish: date
    # The PERT-CPM quantity and unit: the quantity done on a line is entered in this unit.
    unit: str | None = None
    quantity: float | None = None


MatchingStatus = Literal["idle", "running", "done", "failed"]


class LogbookLinksResponse(BaseModel):
    logbook_id: str
    log_date: date
    # Only a verified logbook can be linked; a logbook still under review has no lines here.
    linkable: bool
    # The AI has matched this logbook's lines (False: matching failed or the logbook was verified
    # before matching existed; the site engineer may run it with "Match lines").
    matched: bool
    # The background matching: idle (never started), running, done, or failed with matching_error
    # (plain language; a run cut off before finishing is failed too).
    matching_status: MatchingStatus
    matching_error: str | None
    match_threshold: float
    lines: list[LogbookLineResponse]
    activities: list[LinkableActivityResponse]


class SaveLineLinkRequest(BaseModel):
    """Approve the AI's match or choose another activity. link_type "not_activity" still parses
    (older links have it) but the routes refuse it with 422: such lines are rejected instead.
    quantity: the quantity done on that day's line, in the activity's PERT-CPM unit (measured
    progress; blank = estimated from the work day). A percent is refused."""

    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1, max_length=100)
    line_index: int = Field(ge=0, le=100)
    link_type: LineLinkType
    activity_code: str | None = Field(default=None, max_length=20)
    # Approve the line's "completed": allowed only when the line's text says so.
    completed: bool = False
    quantity: float | None = Field(default=None, ge=0, le=1e12)


class LineRequest(BaseModel):
    """One activity line of a verified logbook (reject its AI match)."""

    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1, max_length=100)
    line_index: int = Field(ge=0, le=100)


class SaveLineLinksRequest(BaseModel):
    """Several lines of one verified logbook, saved together (all or none)."""

    model_config = ConfigDict(extra="forbid")

    links: list[SaveLineLinkRequest] = Field(min_length=1, max_length=100)


class ActivityProgressResponse(BaseModel):
    code: str
    description: str
    weight_percent: float
    is_critical: bool
    planned_start: date
    planned_finish: date
    planned_percent: float
    actual_percent: float
    slippage: float
    actual_start: date | None
    actual_finish: date | None
    last_progress_date: date | None
    forecast_finish: date | None
    delay_days: int
    late_critical: bool
    # Verified logbook dates with an approved match (site records: they earn no progress), and the
    # SWA date on which the activity reached 100%.
    work_days: int
    completed_on: date | None


class CurvePointResponse(BaseModel):
    day: date
    planned: float
    actual: float | None  # the latest SWA's total (a step line); None without an SWA and after as_of
    logbook: bool  # a verified logbook of this date exists


class OrphanedProgressResponse(BaseModel):
    code: str
    work_days: int
    last_date: date


class UnmatchedLogbookResponse(BaseModel):
    """A verified logbook with activity lines that were never matched to the PERT-CPM."""

    id: str
    log_date: date


class ProjectProgressResponse(BaseModel):
    """Planned vs. actual progress as of a date. available is False without PERT-CPM activities."""

    available: bool
    as_of: date
    weighting: Literal["amount", "duration"] | None
    planned_percent: float | None
    actual_percent: float | None
    slippage: float | None
    status: ProgressStatusName | None
    thresholds: dict[str, float]
    verified_logbooks: int
    last_verified_date: date | None
    activities: list[ActivityProgressResponse]
    curve: list[CurvePointResponse]
    orphaned: list[OrphanedProgressResponse]
    # Matching runs only on request ("Match lines"): verified logbooks still waiting for it. Only
    # for those who see the logbooks, and only once there are PERT-CPM activities to match to.
    unmatched_logbooks: list[UnmatchedLogbookResponse] = []
    # The latest uploaded SWA on or before as_of: the actual ({"as_of", "actual_percent", "filename"}), or None.
    swa: dict | None = None


class SheetPeriodResponse(BaseModel):
    label: str
    start: date
    end: date
    start_day: int  # offset from the sheet's first day
    end_day: int  # exclusive
    has_actual: bool  # starts on or before the latest SWA


class SheetWorkDayResponse(BaseModel):
    log_date: date
    day: int
    heavy_rain_hours: int  # a site record: no effect on the progress
    lines: list[str]  # the approved logbook lines (empty for contractors, who see no logbooks)


class SheetRowResponse(BaseModel):
    code: str
    item_no: str | None
    work_group: str | None
    description: str
    unit: str | None
    quantity: float | None
    unit_cost: float | None
    amount: float | None
    weight_percent: float
    duration_days: int
    planned_start: date
    planned_finish: date
    start_day: int
    end_day: int
    is_critical: bool
    late_critical: bool
    actual_percent: float
    completed_on: date | None
    planned_periods: list[float]
    actual_periods: list[float | None]
    work_days: list[SheetWorkDayResponse]


class SheetResourceResponse(BaseModel):
    name: str
    periods: list[int | None]


class ProgressSheetResponse(BaseModel):
    """The project's progress in the official PERT-CPM layout (services/progress_sheet.py).
    available is False without PERT-CPM activities: the blank form then has only the project's
    header and calendar-month periods, with no rows and no values."""

    available: bool
    has_baseline: bool  # the original PERT-CPM file is uploaded
    # Without a schedule: why none was read from the baseline (a PDF or image cannot be read).
    schedule_problem: str | None
    project_name: str
    location: str
    duration_days: int
    project_start: date
    project_end: date
    first_day: date | None
    total_days: int
    weighting: Literal["amount", "duration"] | None
    latest_verified_date: date | None
    verified_logbooks: int
    latest_swa_date: date | None = None  # the actual values stop at it (none: no actual yet)
    total_cost: float | None
    periods_from_file: bool  # the bar chart's own period headers (else calendar months)
    # Where the planned dates came from (ProjectActivity.source: import_cpm, import_dates, import_bars).
    schedule_source: str | None
    shows_logbook_lines: bool
    periods: list[SheetPeriodResponse]
    rows: list[SheetRowResponse]
    planned_percent: list[float]
    planned_cumulative: list[float]
    planned_amount: list[float] | None
    planned_amount_cumulative: list[float] | None
    actual_percent: list[float | None]
    actual_cumulative: list[float | None]
    actual_amount: list[float | None] | None
    actual_amount_cumulative: list[float | None] | None
    manpower: list[SheetResourceResponse]
    equipment: list[SheetResourceResponse]
    logbook_days: list[int]
