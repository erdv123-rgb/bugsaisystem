import asyncio
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import logging
from functools import lru_cache
from typing import Any, cast
from urllib.parse import quote

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rag_backend.api.schemas import (
    ActivityScheduleSummaryResponse,
    AddProjectMemberRequest,
    AdminOverview,
    AdminUserSummary,
    AdminUserDeleteRequest,
    AdminUserUpdate,
    DeletedUserResponse,
    ActiveSessionResponse,
    AuditLogEntryResponse,
    AuditLogPageResponse,
    FailedLoginCount,
    FailedLoginsResponse,
    LockedAccountResponse,
    AssignableUserResponse,
    AlertSourceResponse,
    AlertsResponse,
    AuthProvidersResponse,
    ContractorNotificationResponse,
    ContractorNotificationsResponse,
    CreateDssDocumentRequest,
    CreateProjectRequest,
    ChangePasswordRequest,
    CurrentUserResponse,
    ProfileResponse,
    ProfileUpdate,
    DssDocumentResponse,
    ActivityProgressResponse,
    CurvePointResponse,
    DailyLogbookResponse,
    DailyLogbookSummaryResponse,
    DeletedProjectResponse,
    ProjectDeletionSummaryResponse,
    LinkableActivityResponse,
    LineLinkResponse,
    LineMatchResponse,
    LineRequest,
    LogbookLineResponse,
    LogbookLinksResponse,
    MatchingStatus,
    OrphanedProgressResponse,
    ProgressSheetResponse,
    ProjectProgressResponse,
    SaveLineLinkRequest,
    SaveLineLinksRequest,
    DashboardResponse,
    DeletedLogbookResponse,
    LogbookFileResponse,
    SaveLogbookReviewRequest,
    GeocodePlace,
    GeocodeResponse,
    GoogleCallbackRequest,
    GoogleStartResponse,
    PasswordSetupInfoRequest,
    PasswordSetupInfoResponse,
    PasswordSetupRequest,
    PasswordSetupRequiredResponse,
    LoginRequest,
    LoginResponse,
    ManagerAlertResponse,
    SlippageAlertResponse,
    WeatherAlertResponse,
    WeatherUnavailableResponse,
    NotificationLetterResponse,
    NotificationPlanChangeResponse,
    NotificationProgressResponse,
    PertCpmBaseline,
    PertCpmRevisionResponse,
    EditActivitiesRequest,
    ProjectActivitiesResponse,
    ProjectActivityResponse,
    ProjectDetailResponse,
    ProjectDocumentResponse,
    ProjectLetterResponse,
    ProjectMemberResponse,
    ProjectResponse,
    ProjectWeatherResponse,
    RemovedProjectMemberResponse,
    ImportedActivityResponse,
    ReviewRevisionRequest,
    ScheduleAutoImportResponse,
    ScheduleImportResponse,
    UnmatchedLogbookResponse,
    SendDssDocumentRequest,
    UpdateDssDocumentRequest,
    UpdateProjectLocationRequest,
    CreateWeeklyReportRequest,
    WeeklyReportResponse,
    WeeklyReportSummaryResponse,
    WeeklyReportWeekResponse,
    ContractChangeRequest,
    CreateMonthlyReportRequest,
    MonthlyReportMonthResponse,
    MonthlyReportResponse,
    MonthlyReportSummaryResponse,
)
from rag_backend.config.settings import get_settings
from rag_backend.database.errors import violates_unique
from rag_backend.database.postgres import get_db_session, get_session_factory
from rag_backend.database.repositories import (
    AuditFilters,
    SwaUploadRepository,
    AuditLogRepository,
    UserSessionRepository,
    DailyLogbookRepository,
    DocumentMetadataRepository,
    DssDocumentRepository,
    LetterRepository,
    LogbookLineLinkRepository,
    LogbookLineMatchRepository,
    ManagerAlertRepository,
    ProgressStatusRepository,
    ProjectDeletionRepository,
    PertCpmRevisionRepository,
    ProjectActivityRepository,
    ProjectRepository,
    UserDeletionRepository,
    UserRepository,
    WeeklyReportRepository,
    ContractChangeRepository,
    MonthlyReportRepository,
    link_values,
    weather_clock,
)
from rag_backend.middleware import verify_api_key
from rag_backend.database.models import (
    DailyLogbook,
    SwaUpload,
    DocumentMetadata,
    DssDocument,
    LogbookLineLink,
    LogbookLineMatch,
    ManagerAlert,
    PertCpmRevision,
    Project,
    ProjectActivity,
    ProjectLetter,
    ProjectMember,
    ProjectSchedulePeriod,
    User,
    UserSession,
    AuditLogEntry,
    WeeklyReport,
    ContractChange,
    MonthlyReport,
)
from rag_backend.middleware.auth import (
    CurrentUser,
    require_admin,
    require_authenticated_user,
    require_role,
    require_roles,
    require_workspace_user,
)
from rag_backend.services.auth_service import (
    PASSWORD_SETUP_TTL_SECONDS,
    create_password_setup_token,
    create_session_token,
    dummy_password_hash,
    hash_password,
    new_session_id,
    normalize_username,
    read_password_setup_token,
    verify_password,
)
from rag_backend.services import audit, security
from rag_backend.services.embedding_service import ChunkEmbeddingService
from rag_backend.services.file_validation import (
    UploadValidationError,
    file_extension,
    sanitize_filename,
    validate_file_content,
)
from rag_backend.services.google_oauth_service import (
    GoogleSignInError,
    GoogleTokenClient,
    not_configured,
    read_transaction,
    resolve_google_user,
    start_google_sign_in,
    validate_id_token,
)
from rag_backend.services import local_time
from rag_backend.services.llm_service import GeminiChatService, single_attempt_chat_model
from rag_backend.services.rerank_service import CohereRerankService
from rag_backend.services.roles import (
    ADMIN,
    ALERT_ROLES,
    CONTRACTOR,
    DAILY_LOGBOOK,
    DASHBOARD_ROLES,
    LETTER_SENDER_ROLES,
    LOGBOOK_EDITOR_ROLES,
    LOGBOOK_UPLOADER_ROLES,
    LOGBOOK_VIEWER_ROLES,
    NOTIFICATION_ROLES,
    PLAN_REVIEWER_ROLES,
    REVISION_UPLOADER_ROLES,
    PENDING,
    PERT_CPM,
    PROJECT_ACTIVITY_EDITOR_ROLES,
    SWA_UPLOAD_ROLES,
    PROJECT_ADMIN_ROLES,
    PROJECT_DOCUMENT_UPLOADERS,
    PROJECT_LOCATION_EDITOR_ROLES,
    PROJECT_DELETER_ROLES,
    PROJECT_MEMBER_MANAGER_ROLES,
    PROGRESS_EDITOR_ROLES,
    DAILY_MEMORANDUM,
    DSS_EDITOR_ROLES,
    DSS_LETTER_CATEGORIES,
    DSS_VIEWER_ROLES,
    LETTER_BODY_MAX,
    SITE_REPORT,
    WEATHER_ADVISORY_ROLES,
    WEATHER_REPORT,
    WEEKLY_REPORT_EDITOR_ROLES,
    WEEKLY_REPORT_VIEWER_ROLES,
    MONTHLY_REPORT_EDITOR_ROLES,
    MONTHLY_REPORT_VIEWER_ROLES,
    CONTRACT_CHANGE_ROLES,
)
from rag_backend.services.daily_memos import NO_LOGBOOK, PROGRESS_TYPES, MemoInput, clean_notes, generate_memo, memo_problem
from rag_backend.services.dss_documents import (
    GENERATION_STALE_AFTER,
    GENERATION_STOPPED,
    MEMO_TITLES,
    REQUEST_DEADLINE_SECONDS as DSS_REQUEST_DEADLINE_SECONDS,
    TITLES as DSS_TITLES,
    CatchUpInput,
    DailyInput,
    DssGenerationError,
    DssWriter,
    NothingToGenerateError,
    behind_rows,
    fact_json,
    generate_catch_up,
    generate_daily,
    letter_closing,
    letter_header,
    letter_text,
    subject_for,
    without_citations,
)
from rag_backend.services.project_retriever import ProjectRecordRetriever, RecordScope, scope_for_account
from rag_backend.services.project_records import concern_rows
from rag_backend.services.boq import BOQ_SOURCE, boq_items, project_cost
from rag_backend.services.monthly_reports import (
    BEFORE_START_MONTH,
    FUTURE_MONTH,
    NO_SCHEDULE,
    NO_SWA_FOR_MONTH,
    NO_VERIFIED_LOGBOOK_MONTH,
    NOT_FIRST_OF_MONTH,
    ContractValues,
    MonthSwa,
    as_of_date,
    build_monthly_report,
    mpr_no,
    report_months,
    revise_contract,
)
from rag_backend.services.weekly_reports import (
    BEFORE_START,
    NO_VERIFIED_LOGBOOK,
    NOT_A_MONDAY,
    ReportProject,
    build_weekly_report,
    records_problem,
    report_weeks,
    war_no,
)
from rag_backend.services.document_storage import INLINE_MEDIA_TYPES, DocumentStorage, media_type_for
from rag_backend.services.vector_store_service import QdrantVectorStoreService
from rag_backend.services.geocoding_service import GeocodingUnavailableError, NominatimClient
from rag_backend.services.logbook_extraction import (
    ACTIVITY_CATEGORIES,
    EQUIPMENT_TYPES,
    MANPOWER_ROLES,
    MAX_SCAN_BYTES,
    READING_TIMEOUT_SECONDS,
    REVIEW_THRESHOLD,
    GeminiRestFallback,
    LogbookDataError,
    LogbookExtractionUnavailableError,
    LogbookReader,
    LogbookReaderBusyError,
    validate_extraction,
    validate_reviewed_data,
    values_needing_review,
    without_suggestions,
)
from rag_backend.services.logbook_ocr import OcrLogbookReader, build_ocr_logbook_reader
from rag_backend.services.logbook_matching import (
    MATCH_THRESHOLD,
    MATCHING_STALE_AFTER,
    MATCHING_STOPPED,
    MATCHING_TIMEOUT_SECONDS,
    QUOTA,
    REQUEST_DEADLINE_SECONDS,
    ActivityInput,
    LogbookLineInput,
    LogbookLineMatcher,
    LogbookMatchingUnavailableError,
    batches,
    match_category,
    matching_is_stale,
    states_hint,
)
from rag_backend.services.progress import (
    SLIPPAGE_AHEAD,
    SLIPPAGE_BEHIND,
    SLIPPAGE_CRITICAL,
    SLIPPAGE_FAR_AHEAD,
    ApprovedMatch,
    PlannedActivity,
    ProjectProgress,
    SwaAnchor,
    project_progress,
    status_message,
)
from rag_backend.services.project_index import ProjectIndexer, ProjectRecordStore
from rag_backend.services.progress_sheet import PeriodInput, SheetActivity, blank_periods, build_sheet, logbook_counts
from rag_backend.services.pert_cpm import summarize
from rag_backend.services.schedule_build import SOURCE_BY_BASIS, ImportedSchedule, build_schedule
from rag_backend.services.swa_excel import SwaExcelError, activity_shares, build_content as build_swa_content, has_errors as swa_has_errors, read_swa_excel
from rag_backend.services.schedule_edit import NO_SCHEDULE_YET, EditedActivity, ScheduleEditError, rebuild as rebuild_schedule
from rag_backend.services.schedule_import import MAX_IMPORT_BYTES, ImportedTable, ScheduleImportError, file_type_problem, import_schedule_table
from rag_backend.services.project_alerts import SLIPPAGE_TITLES, SevereWeather, severe_weather, slippage_alert_kind
from rag_backend.services.weather_advisory import ScheduledActivity, activities_at_risk, missing_project_data, raining_now, weather_advisories
from rag_backend.services.weather_cache import DatabaseWeatherStore
from rag_backend.services.weather_service import MET_NORWAY, CachedForecast, OpenMeteoClient, WeatherUnavailableError

logger = logging.getLogger(__name__)

# Every endpoint requires the shared API key sent by the Next.js server; only then is the client's
# IP it forwards taken (services/security.py).
router = APIRouter(prefix="/api/v1", tags=["rag"], dependencies=[Depends(verify_api_key), Depends(security.capture_client)])


# The clients below are thread-safe HTTP/gRPC clients without per-request state,
# so one instance of each is reused for the lifetime of the process.
@lru_cache(maxsize=1)
def get_embedding_service() -> ChunkEmbeddingService:
    return ChunkEmbeddingService()


@lru_cache(maxsize=1)
def get_vector_store_service() -> QdrantVectorStoreService:
    return QdrantVectorStoreService()


@lru_cache(maxsize=1)
def get_rerank_service() -> CohereRerankService:
    return CohereRerankService()


@lru_cache(maxsize=1)
def get_llm_service() -> GeminiChatService:
    return GeminiChatService()


def get_document_storage(
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> DocumentStorage:
    """The stored_files table; files still in DOCUMENT_STORAGE_DIR (kept there before 0030) are read too."""
    return DocumentStorage(session_factory, legacy_root=get_settings().document_storage_dir)


def _stored_file_response(content: bytes, storage_key: str, filename: str, *, inline: bool = True) -> Response:
    """A stored file, byte for byte, with the headers FileResponse sent when the files were on disk
    (PDF and images open in the browser when inline; every other type is downloaded)."""
    media_type = media_type_for(storage_key)
    disposition = "inline" if inline and media_type in INLINE_MEDIA_TYPES else "attachment"
    quoted = quote(filename)
    disposition += f"; filename*=utf-8''{quoted}" if quoted != filename else f'; filename="{filename}"'
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": disposition, "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


# Shared so their caches (and Nominatim's 1-request-per-second spacing) cover every request.
# The weather client keeps the last forecast per place in the weather_cache table too, so a
# restart or a failed refresh still has one (services/weather_service.py).
@lru_cache(maxsize=1)
def get_weather_client() -> OpenMeteoClient:
    settings = get_settings()
    return OpenMeteoClient(
        cache_seconds=settings.weather_cache_minutes * 60,
        store=DatabaseWeatherStore(get_session_factory()),
        force_met_norway=settings.weather_force_met_norway,
    )


def _weather_source(provider: str) -> dict:
    """The provider of a forecast and its CC BY 4.0 credit, for ProjectWeatherResponse."""
    return {"provider": provider, "source": "MET Norway (CC BY 4.0)" if provider == MET_NORWAY else "Open-Meteo.com (CC BY 4.0)"}


@lru_cache(maxsize=1)
def get_geocoding_client() -> NominatimClient:
    return NominatimClient(user_agent=get_settings().geocoding_user_agent)


# The Daily Logbook scan: LOGBOOK_READER=gemini (default) lets the Gemini chat model read the image
# itself (vision, structured output); LOGBOOK_READER=ocr reads it with the OCR engines of
# LOGBOOK_OCR_ENGINES and places the text into the form with an LLM (services/logbook_ocr.py).
# The Gemini reader makes one attempt per model (no hidden retries): when a model is busy (503/429)
# or too slow, the models of LOGBOOK_FALLBACK_MODEL read the scan instead, one after another.
@lru_cache(maxsize=1)
def get_logbook_reader() -> LogbookReader | OcrLogbookReader:
    settings = get_settings()
    if settings.logbook_reader == "ocr":
        return build_ocr_logbook_reader(settings)
    llm = single_attempt_chat_model(
        model=settings.gemini_chat_model, api_key=settings.google_api_key, timeout_seconds=READING_TIMEOUT_SECONDS
    )
    fallbacks = [
        GeminiRestFallback(settings.google_api_key, model=model, thinking_level=settings.logbook_fallback_thinking_level)
        for model in settings.logbook_fallback_model_list
    ]
    return LogbookReader(llm, model_name=settings.gemini_chat_model, fallbacks=fallbacks)


# A verified logbook's activity lines are matched to the PERT-CPM by the same model (text only),
# through its own client: one attempt per call (no hidden retries) and no thinking.
@lru_cache(maxsize=1)
def get_logbook_matcher() -> LogbookLineMatcher:
    settings = get_settings()
    llm = single_attempt_chat_model(
        model=settings.gemini_chat_model, api_key=settings.google_api_key, timeout_seconds=REQUEST_DEADLINE_SECONDS
    )
    fallbacks = [
        (model, single_attempt_chat_model(model=model, api_key=settings.google_api_key, timeout_seconds=REQUEST_DEADLINE_SECONDS))
        for model in settings.gemini_fallback_models_for(settings.gemini_chat_model)
    ]
    return LogbookLineMatcher(
        llm, model_name=settings.gemini_chat_model, timeout_seconds=MATCHING_TIMEOUT_SECONDS,
        thinking_budget=settings.gemini_matching_thinking_budget, fallbacks=fallbacks,
    )


# --- The project knowledge index (Stage 3; services/project_index.py) ------------------------------
# The project records live in their own Qdrant collection on the same client as the personal
# documents. A change to the project data re-indexes that project after the response (only
# changed records are embedded); a failure is logged and never reaches the user.


def get_project_record_store(vector_store: QdrantVectorStoreService = Depends(get_vector_store_service)) -> ProjectRecordStore:
    return ProjectRecordStore(vector_store.client, get_settings().qdrant_project_collection)


def get_project_indexer(
    store: ProjectRecordStore = Depends(get_project_record_store),
    embedding_service: ChunkEmbeddingService = Depends(get_embedding_service),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> ProjectIndexer:
    return ProjectIndexer(
        store, embedding_service, session_factory, load_project_progress,
        batch_pause_seconds=get_settings().project_index_batch_pause_seconds,
    )


class ProjectIndexSync:
    """Re-indexes a project after the response (a deleted project's records are removed)."""

    def __init__(self, background_tasks: BackgroundTasks, indexer: ProjectIndexer) -> None:
        self.background_tasks = background_tasks
        self.indexer = indexer

    def changed(self, project_id: uuid.UUID | str) -> None:
        self.background_tasks.add_task(self.indexer.sync_quietly, project_id)


def get_project_index_sync(background_tasks: BackgroundTasks, indexer: ProjectIndexer = Depends(get_project_indexer)) -> ProjectIndexSync:
    return ProjectIndexSync(background_tasks, indexer)


@router.post("/auth/login", response_model=LoginResponse, dependencies=[Depends(security.limit_sign_in)])
async def login(
    payload: LoginRequest,
    db_session: AsyncSession = Depends(get_db_session),
) -> LoginResponse:
    """Password sign-in. Every attempt is in the audit log. LOCKOUT_MAX_ATTEMPTS wrong passwords in
    a row lock the account for LOCKOUT_SECONDS (even the right password is refused meanwhile)."""
    settings = get_settings()
    users = UserRepository(db_session)
    # payload.username is a normalized email address or username.
    if "@" in payload.username:
        user = await users.get_by_email(payload.username)
    else:
        user = await users.get_by_username(payload.username)
    failed = dict(actor=user.username if user else payload.username, actor_role=user.role if user else None, target_type="user")
    if user is not None:
        locked_for = security.lock_seconds_left(user.locked_until, local_time.now_utc())
        if locked_for:
            await audit.record(db_session, audit.LOGIN_FAILED, **failed, target_id=user.username, details={"method": "password", "reason": "locked"})
            raise security.account_locked(locked_for)
    # Accounts that have not created a password yet can never sign in this way.
    stored_hash = user.password_hash if user is not None and user.password_hash else None
    password_ok = await asyncio.to_thread(
        verify_password, payload.password, stored_hash or dummy_password_hash()
    )
    if user is None or stored_hash is None or not user.is_active or not password_ok:
        reason = "unknown_account" if user is None else "no_password" if stored_hash is None else "wrong_password" if not password_ok else "inactive"
        locked = reason == "wrong_password" and await users.record_failed_login(
            user, max_attempts=settings.lockout_max_attempts, lock_seconds=settings.lockout_seconds, now=local_time.now_utc()
        )
        await audit.record(
            db_session, audit.LOGIN_FAILED, **failed, target_id=user.username if user else None, details={"method": "password", "reason": reason}
        )
        if locked:
            await audit.record(
                db_session, audit.ACCOUNT_LOCKED, **failed, target_id=user.username,
                details={"attempts": settings.lockout_max_attempts, "seconds": settings.lockout_seconds},
            )
            raise security.account_locked(settings.lockout_seconds)
        raise HTTPException(status_code=401, detail="Incorrect username or password.")

    if user.failed_login_count or user.locked_until is not None:
        await users.clear_lock(user)
    return await _session_for(user, db_session, method="password")


async def _session_for(user: User, db_session: AsyncSession, *, method: str) -> LoginResponse:
    """Issue the application's own session token (used by every sign-in method), with its
    user_sessions row, and record the sign-in."""
    ttl_seconds = get_settings().session_ttl_hours * 3600
    now = local_time.now_utc()
    user_session = await UserSessionRepository(db_session).create(
        UserSession(
            id=new_session_id(), user_id=user.id, username=user.username, created_at=now, last_seen_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds), ip_address=security.client_ip(), user_agent=security.client_user_agent(),
        )
    )
    await audit.record(
        db_session, audit.LOGIN_SUCCESS, user, target_type="session", target_id=user_session.id, details={"method": method}
    )
    return LoginResponse(
        access_token=create_session_token(user.username, user.password_hash, ttl_seconds, user_session.id),
        expires_in=ttl_seconds,
        username=user.username,
        role=user.role,
    )


@router.post("/auth/logout")
async def logout(
    current_user: CurrentUser = Depends(require_authenticated_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, bool]:
    """End this session: its token is refused from now on (also if it was copied)."""
    sessions = UserSessionRepository(db_session)
    user_session = await sessions.get(current_user.session_id) if current_user.session_id else None
    if user_session is not None:
        await sessions.revoke(user_session, by=current_user.username, now=local_time.now_utc())
    await audit.record(db_session, audit.LOGOUT, current_user, target_type="session", target_id=current_user.session_id)
    return {"ok": True}


@router.get("/auth/me", response_model=CurrentUserResponse)
async def read_current_user(
    current_user: CurrentUser = Depends(require_authenticated_user),
) -> CurrentUserResponse:
    return CurrentUserResponse(
        username=current_user.username, role=current_user.role, name=current_user.name
    )


@router.get("/auth/providers", response_model=AuthProvidersResponse)
async def auth_providers() -> AuthProvidersResponse:
    return AuthProvidersResponse(password=True, google=get_settings().google_oauth_enabled)


def get_google_token_client() -> GoogleTokenClient:
    return GoogleTokenClient()


def _google_error(error: GoogleSignInError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status_code,
        content={"detail": error.message, "error_code": error.error_code},
    )


@router.post("/auth/google/start", response_model=GoogleStartResponse)
async def google_sign_in_start():
    try:
        authorization_url, transaction = start_google_sign_in(get_settings())
    except GoogleSignInError as error:
        return _google_error(error)
    return GoogleStartResponse(authorization_url=authorization_url, transaction=transaction)


@router.post("/auth/google/callback", response_model=LoginResponse | PasswordSetupRequiredResponse)
async def google_sign_in_callback(
    payload: GoogleCallbackRequest,
    db_session: AsyncSession = Depends(get_db_session),
    token_client: GoogleTokenClient = Depends(get_google_token_client),
):
    settings = get_settings()
    wait = security.sign_in_wait()
    if wait:
        return JSONResponse(
            status_code=429, headers={"Retry-After": str(wait)},
            content={"detail": security.sign_in_limited_message(wait), "error_code": security.RATE_LIMITED},
        )
    users = UserRepository(db_session)
    try:
        if not settings.google_oauth_enabled:
            raise not_configured()
        transaction = read_transaction(payload.transaction, payload.state)
        tokens = await token_client.exchange_code(
            code=payload.code,
            code_verifier=transaction["verifier"],
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret,
            redirect_uri=settings.google_redirect_uri,
        )
        id_token = tokens.get("id_token") if isinstance(tokens, dict) else None
        if not isinstance(id_token, str):
            raise GoogleSignInError("google_failed", "Google sign-in failed. Please try again.", 401)
        identity = validate_id_token(
            id_token, client_id=settings.google_client_id, nonce=transaction["nonce"]
        )
        known = await users.get_by_google_subject(identity.subject) or (identity.email and await users.get_by_email(identity.email))
        user = await resolve_google_user(users, DocumentMetadataRepository(db_session), identity)
    except GoogleSignInError as error:
        return _google_error(error)

    if not known:
        await audit.record(
            db_session, audit.ACCOUNT_CREATED, user, target_type="user", target_id=user.username, details={"source": "google", "role": user.role}
        )
    # Google sign-in respects the lockout of the password sign-in.
    locked_for = security.lock_seconds_left(user.locked_until, local_time.now_utc())
    if locked_for:
        await audit.record(
            db_session, audit.LOGIN_FAILED, user, target_type="user", target_id=user.username, details={"method": "google", "reason": "locked"}
        )
        return JSONResponse(
            status_code=423, headers={"Retry-After": str(locked_for)},
            content={"detail": security.locked_message(locked_for), "error_code": security.ACCOUNT_LOCKED},
        )
    if not user.password_hash:
        # First Google sign-in (or an account created with --google-only): the user must
        # create a password for this system before any session is issued.
        return PasswordSetupRequiredResponse(
            setup_token=create_password_setup_token(user.username, identity.subject),
            expires_in=PASSWORD_SETUP_TTL_SECONDS,
            username=user.username,
            email=user.email,
        )
    # Same session as a password sign-in. The role comes from the database.
    return await _session_for(user, db_session, method="google")


def _setup_error(error_code: str, message: str, status_code: int) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content={"detail": message, "error_code": error_code}
    )


async def _user_for_setup_token(users: UserRepository, setup_token: str):
    """Return the account a setup token belongs to, or an error response."""
    claims = read_password_setup_token(setup_token)
    user = await users.get_by_username(claims[0]) if claims else None
    if claims is None or user is None or user.google_subject_id != claims[1]:
        return None, _setup_error(
            "setup_expired",
            "Your account setup link has expired. Please continue with Google again.",
            400,
        )
    if not user.is_active:
        return None, _setup_error(
            "account_inactive",
            "Your account has been deactivated. Please contact the administrator.",
            403,
        )
    if user.password_hash:
        return None, _setup_error(
            "password_already_set",
            "A password is already set for this account. Sign in with your email and password.",
            409,
        )
    return user, None


@router.post("/auth/password-setup/info", response_model=PasswordSetupInfoResponse)
async def password_setup_info(
    payload: PasswordSetupInfoRequest,
    db_session: AsyncSession = Depends(get_db_session),
):
    user, error = await _user_for_setup_token(UserRepository(db_session), payload.setup_token)
    if error is not None:
        return error
    return PasswordSetupInfoResponse(username=user.username, email=user.email)


@router.post("/auth/password-setup", response_model=LoginResponse, dependencies=[Depends(security.limit_sign_in)])
async def password_setup(
    payload: PasswordSetupRequest,
    db_session: AsyncSession = Depends(get_db_session),
):
    """Create the first password for a Google-verified account, then sign the user in.

    This is a password for this system only; the Google password is never involved.
    The role is not changed (new accounts stay "pending" until an administrator acts).
    """
    users = UserRepository(db_session)
    user, error = await _user_for_setup_token(users, payload.setup_token)
    if error is not None:
        return error
    password_hash = await asyncio.to_thread(hash_password, payload.password)
    user = await users.update_user(user, password_hash=password_hash)
    return await _session_for(user, db_session, method="password_setup")


# --- The signed-in user's own profile -------------------------------------------------------------
# Only the display name and the password can be changed here; the username, email and role never
# (roles are changed by an admin).


async def _own_account(users: UserRepository, current_user: CurrentUser) -> User:
    user = await users.get_by_username(current_user.username)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    return user


async def _profile_of(user: User, current_user: CurrentUser, db_session: AsyncSession) -> ProfileResponse:
    last_login = await AuditLogRepository(db_session).last_sign_in(user.username, other_than_session=current_user.session_id)
    return ProfileResponse(
        username=user.username, name=user.name, email=user.email, role=user.role,
        has_password=bool(user.password_hash), google_linked=user.google_subject_id is not None,
        created_at=user.created_at, last_login_at=last_login,
    )


@router.get("/auth/profile", response_model=ProfileResponse)
async def read_profile(
    current_user: CurrentUser = Depends(require_authenticated_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ProfileResponse:
    user = await _own_account(UserRepository(db_session), current_user)
    return await _profile_of(user, current_user, db_session)


@router.patch("/auth/profile", response_model=ProfileResponse)
async def update_profile(
    payload: ProfileUpdate,
    current_user: CurrentUser = Depends(require_authenticated_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ProfileResponse:
    """Change the signed-in user's display name (the only editable field)."""
    users = UserRepository(db_session)
    user = await _own_account(users, current_user)
    if payload.name != user.name:
        user = await users.update_user(user, name=payload.name)
        await audit.record(db_session, audit.PROFILE_UPDATED, current_user, target_type="user", target_id=user.username, details={"field": "name"})
    return await _profile_of(user, current_user, db_session)


@router.post("/auth/change-password", response_model=LoginResponse, dependencies=[Depends(security.limit_sign_in)])
async def change_password(
    payload: ChangePasswordRequest,
    current_user: CurrentUser = Depends(require_authenticated_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> LoginResponse:
    """Change the signed-in user's password; the current password is required.

    A wrong current password counts like a wrong sign-in (LOCKOUT_MAX_ATTEMPTS lock the account).
    Afterwards every other session of the user ends (their tokens carry the old password's
    fingerprint) and this browser gets a new session, so the user stays signed in here.
    """
    settings = get_settings()
    users = UserRepository(db_session)
    user = await _own_account(users, current_user)
    if not user.password_hash:
        raise HTTPException(status_code=409, detail="This account has no password yet. Continue with Google to create one.")
    attempt = dict(target_type="user", target_id=user.username)
    locked_for = security.lock_seconds_left(user.locked_until, local_time.now_utc())
    if locked_for:
        await audit.record(db_session, audit.LOGIN_FAILED, current_user, **attempt, details={"method": "password_change", "reason": "locked"})
        raise security.account_locked(locked_for)
    if not await asyncio.to_thread(verify_password, payload.current_password, user.password_hash):
        locked = await users.record_failed_login(
            user, max_attempts=settings.lockout_max_attempts, lock_seconds=settings.lockout_seconds, now=local_time.now_utc()
        )
        await audit.record(db_session, audit.LOGIN_FAILED, current_user, **attempt, details={"method": "password_change", "reason": "wrong_password"})
        if locked:
            await audit.record(
                db_session, audit.ACCOUNT_LOCKED, current_user, **attempt,
                details={"attempts": settings.lockout_max_attempts, "seconds": settings.lockout_seconds},
            )
            raise security.account_locked(settings.lockout_seconds)
        # 400, not 401: the user is still signed in.
        raise HTTPException(status_code=400, detail="The current password is incorrect.")

    password_hash = await asyncio.to_thread(hash_password, payload.new_password)
    user = await users.update_user(user, password_hash=password_hash)
    if user.failed_login_count or user.locked_until is not None:
        await users.clear_lock(user)
    ended = await UserSessionRepository(db_session).revoke_all_for_user(user.id, by=user.username, now=local_time.now_utc())
    await audit.record(db_session, audit.PASSWORD_CHANGED, current_user, **attempt, details={"sessions_ended": ended})
    return await _session_for(user, db_session, method="password_change")


def _admin_summary(user: User) -> AdminUserSummary:
    return AdminUserSummary(
        username=user.username,
        email=user.email,
        name=user.name,
        role=user.role,
        is_active=user.is_active,
        has_password=bool(user.password_hash),
        google_linked=user.google_subject_id is not None,
        created_at=user.created_at,
    )


@router.get("/admin/users", response_model=list[AdminUserSummary])
async def admin_list_users(
    _: CurrentUser = Depends(require_admin),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[AdminUserSummary]:
    return [_admin_summary(user) for user in await UserRepository(db_session).list_users()]


@router.patch("/admin/users/{username}", response_model=AdminUserSummary)
async def admin_update_user(
    username: str,
    payload: AdminUserUpdate,
    current_user: CurrentUser = Depends(require_admin),
    db_session: AsyncSession = Depends(get_db_session),
) -> AdminUserSummary:
    users = UserRepository(db_session)
    try:
        target = await users.get_by_username(normalize_username(username))
    except ValueError:
        target = None
    if target is None:
        raise HTTPException(status_code=404, detail="User not found.")

    if target.username == current_user.username and (
        (payload.role is not None and payload.role != target.role) or payload.is_active is False
    ):
        # Prevents an administrator from locking themselves (and possibly everyone) out.
        raise HTTPException(
            status_code=400,
            detail="You cannot change your own role or deactivate your own account.",
        )

    before_role, before_active = target.role, target.is_active
    updated = await users.update_user(target, role=payload.role, is_active=payload.is_active)
    on_user = dict(target_type="user", target_id=updated.username)
    if updated.role != before_role:
        await audit.record(db_session, audit.ROLE_CHANGED, current_user, **on_user, details={"from": before_role, "to": updated.role})
    if updated.is_active != before_active:
        await audit.record(db_session, audit.ACCOUNT_ACTIVATED if updated.is_active else audit.ACCOUNT_DEACTIVATED, current_user, **on_user)
    return _admin_summary(updated)


@router.delete("/admin/users/{username}", response_model=DeletedUserResponse)
async def admin_delete_user(
    username: str,
    payload: AdminUserDeleteRequest,
    current_user: CurrentUser = Depends(require_admin),
    db_session: AsyncSession = Depends(get_db_session),
) -> DeletedUserResponse:
    """Delete a user account (admins only), confirmed by typing its username. The account, its
    project memberships and its contractor notifications are removed in one transaction; all
    project history stays. Its sessions end at once: a session needs the account. Deactivating
    stays the way to suspend an account without deleting it."""
    users = UserRepository(db_session)
    try:
        target = await users.get_by_username(normalize_username(username))
    except ValueError:
        target = None
    if target is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if payload.confirm_username.strip() != target.username:
        raise HTTPException(status_code=422, detail=f'Type the username "{target.username}" to confirm the deletion.')
    if target.username == current_user.username:
        raise HTTPException(status_code=409, detail="You cannot delete your own account.")
    deletion = UserDeletionRepository(db_session)
    if target.role == ADMIN and target.is_active and await deletion.count_active_admins() <= 1:
        raise HTTPException(status_code=409, detail="This is the last active administrator and cannot be deleted.")

    deleted, role = target.username, target.role
    try:
        counts = await deletion.delete(target)
    except Exception:
        logger.exception("Deleting user %s failed; nothing was removed", deleted)
        raise HTTPException(status_code=500, detail="The account could not be deleted. Nothing was removed; please try again.") from None

    logger.info(
        "User %s (%s) deleted by %s at %s: %s", deleted, role, current_user.username,
        datetime.now(timezone.utc).isoformat(), ", ".join(f"{name} {count}" for name, count in counts.items()),
    )
    await audit.record(db_session, audit.ACCOUNT_DELETED, current_user, target_type="user", target_id=deleted, details={"role": role, **counts})
    return DeletedUserResponse(username=deleted, counts=counts)


# --- Security panel (admin only, Stage 7) ----------------------------------------------------
# Failed sign-ins, locked accounts (Unlock), the audit log and the active sessions (Log out).
# Accounts and security only: no project data is returned here.

AUDIT_PAGE_SIZE_MAX = 100
FAILED_LOGINS_SHOWN = 50


def _audit_entry_response(entry: AuditLogEntry) -> AuditLogEntryResponse:
    return AuditLogEntryResponse(
        id=str(entry.id), created_at=security.aware(entry.created_at), actor=entry.actor, actor_role=entry.actor_role,
        ip_address=entry.ip_address, action=entry.action, target_type=entry.target_type, target_id=entry.target_id, details=entry.details,
    )


async def _admin_target(username: str, db_session: AsyncSession) -> User:
    try:
        target = await UserRepository(db_session).get_by_username(normalize_username(username))
    except ValueError:
        target = None
    if target is None:
        raise HTTPException(status_code=404, detail="User not found.")
    return target


@router.post("/admin/users/{username}/unlock", response_model=AdminUserSummary)
async def admin_unlock_user(
    username: str,
    current_user: CurrentUser = Depends(require_admin),
    db_session: AsyncSession = Depends(get_db_session),
) -> AdminUserSummary:
    """End an account's lock before LOCKOUT_SECONDS have passed (its count of wrong passwords too)."""
    target = await _admin_target(username, db_session)
    was_locked = security.lock_seconds_left(target.locked_until, local_time.now_utc()) > 0
    await UserRepository(db_session).clear_lock(target)
    if was_locked:
        await audit.record(db_session, audit.ACCOUNT_UNLOCKED, current_user, target_type="user", target_id=target.username)
    return _admin_summary(target)


@router.get("/admin/security/failed-logins", response_model=FailedLoginsResponse)
async def admin_failed_logins(
    hours: int = Query(default=24, ge=1, le=24 * 30),
    _: CurrentUser = Depends(require_admin),
    db_session: AsyncSession = Depends(get_db_session),
) -> FailedLoginsResponse:
    """The latest failed sign-ins, and their counts per account and per IP over the last `hours`."""
    since = local_time.now_utc() - timedelta(hours=hours)
    log = AuditLogRepository(db_session)
    recent, _ = await log.page(AuditFilters(action=audit.LOGIN_FAILED, since=since), offset=0, limit=FAILED_LOGINS_SHOWN)

    def counts(rows) -> list[FailedLoginCount]:
        return [FailedLoginCount(value=value, attempts=n, latest=security.aware(latest)) for value, n, latest in rows]

    return FailedLoginsResponse(
        hours=hours,
        recent=[_audit_entry_response(entry) for entry in recent],
        by_account=counts(await log.count_by(AuditLogEntry.actor, audit.LOGIN_FAILED, since, FAILED_LOGINS_SHOWN)),
        by_ip=counts(await log.count_by(AuditLogEntry.ip_address, audit.LOGIN_FAILED, since, FAILED_LOGINS_SHOWN)),
    )


@router.get("/admin/security/locked", response_model=list[LockedAccountResponse])
async def admin_locked_accounts(
    _: CurrentUser = Depends(require_admin),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[LockedAccountResponse]:
    now = local_time.now_utc()
    return [
        LockedAccountResponse(
            username=user.username, role=user.role, locked_until=security.aware(user.locked_until),
            seconds_left=security.lock_seconds_left(user.locked_until, now),
        )
        for user in await UserRepository(db_session).list_locked(now)
    ]


@router.get("/admin/audit", response_model=AuditLogPageResponse)
async def admin_audit_log(
    user: str | None = Query(default=None, max_length=320),
    action: str | None = Query(default=None, max_length=64),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    page: int = Query(default=1, ge=1, le=100_000),
    page_size: int = Query(default=50, ge=1, le=AUDIT_PAGE_SIZE_MAX),
    _: CurrentUser = Depends(require_admin),
    db_session: AsyncSession = Depends(get_db_session),
) -> AuditLogPageResponse:
    """The audit log, newest first. user: what the user did or what was done to their account;
    date_from/date_to: Manila dates, both included."""
    if action and action not in audit.ACTIONS:
        raise HTTPException(status_code=422, detail="Unknown action.")
    if date_from and date_to and date_to < date_from:
        raise HTTPException(status_code=422, detail="The end date is before the start date.")

    def manila_midnight(day: date) -> datetime:
        return datetime(day.year, day.month, day.day, tzinfo=local_time.MANILA).astimezone(timezone.utc)

    filters = AuditFilters(
        user=(user or "").strip().lower() or None,
        action=action or None,
        since=manila_midnight(date_from) if date_from else None,
        until=manila_midnight(date_to + timedelta(days=1)) if date_to else None,
    )
    entries, total = await AuditLogRepository(db_session).page(filters, offset=(page - 1) * page_size, limit=page_size)
    return AuditLogPageResponse(
        entries=[_audit_entry_response(entry) for entry in entries], total=total, page=page, page_size=page_size, actions=list(audit.ACTIONS),
    )


def _session_response(user_session: UserSession, current_user: CurrentUser) -> ActiveSessionResponse:
    return ActiveSessionResponse(
        id=user_session.id, username=user_session.username, created_at=security.aware(user_session.created_at),
        last_seen_at=security.aware(user_session.last_seen_at), expires_at=security.aware(user_session.expires_at),
        ip_address=user_session.ip_address, user_agent=user_session.user_agent, current=user_session.id == current_user.session_id,
    )


@router.get("/admin/sessions", response_model=list[ActiveSessionResponse])
async def admin_active_sessions(
    current_user: CurrentUser = Depends(require_admin),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[ActiveSessionResponse]:
    sessions = await UserSessionRepository(db_session).list_active(local_time.now_utc())
    return [_session_response(user_session, current_user) for user_session in sessions]


@router.post("/admin/sessions/{session_id}/revoke", response_model=ActiveSessionResponse)
async def admin_end_session(
    session_id: str,
    current_user: CurrentUser = Depends(require_admin),
    db_session: AsyncSession = Depends(get_db_session),
) -> ActiveSessionResponse:
    """"Log out": the session ends at once (its next request is refused). Other sessions of the
    user stay; the account is not changed."""
    sessions = UserSessionRepository(db_session)
    now = local_time.now_utc()
    user_session = await sessions.get(session_id[:64])
    if user_session is None or user_session.revoked_at is not None or security.aware(user_session.expires_at) <= now:
        raise HTTPException(status_code=404, detail="This session has already ended.")
    if user_session.id == current_user.session_id:
        raise HTTPException(status_code=409, detail="This is your own session. Use Sign out instead.")
    await sessions.revoke(user_session, by=current_user.username, now=now)
    await audit.record(
        db_session, audit.SESSION_ENDED, current_user, target_type="session", target_id=user_session.id, details={"username": user_session.username}
    )
    return _session_response(user_session, current_user)


# --- Uploads ---------------------------------------------------------------------------
# Every project upload (PERT-CPM, revisions, logbook scans) is checked here first.


async def _read_valid_upload(file: UploadFile) -> tuple[str, str, bytes]:
    """Validate an uploaded file (name, type, size, content). Returns (filename, extension, content)."""
    settings = get_settings()
    allowed_types = settings.allowed_file_type_list
    allowed_list = ", ".join(allowed_types)

    try:
        filename = sanitize_filename(file.filename)
        file_ext = file_extension(filename)
        if not file_ext:
            raise UploadValidationError(
                f"Uploaded file must have an extension. Allowed types: {allowed_list}"
            )
        if file_ext not in allowed_types:
            raise UploadValidationError(
                f"File type .{file_ext} not allowed. Allowed types: {allowed_list}"
            )

        # Read at most one byte past the limit so oversized uploads are never fully loaded
        max_bytes = settings.max_upload_size_mb * 1024 * 1024
        content = await file.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise UploadValidationError(
                f"File size exceeds limit of {settings.max_upload_size_mb}MB.", status_code=413
            )
        if not content:
            raise UploadValidationError("Uploaded file is empty.")

        validate_file_content(file_ext, content)
    except UploadValidationError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from None
    return filename, file_ext, content


# --- Role dashboards ------------------------------------------------------------------
# One endpoint per dashboard, each allowed only for its own role (from the database).
# The Next.js dashboard pages load their data from these endpoints, so opening another
# role's dashboard URL is refused here and the page redirects to the user's own one.


async def _admin_overview(
    db_session: AsyncSession, vector_store_service: QdrantVectorStoreService
) -> AdminOverview:
    users = UserRepository(db_session)
    by_role = await users.count_by_role()
    try:
        await asyncio.to_thread(vector_store_service.ping)
        vector_store = "ok"
    except Exception:
        logger.warning("Admin overview: Qdrant is unavailable", exc_info=True)
        vector_store = "unavailable"
    return AdminOverview(
        users_total=sum(by_role.values()),
        users_by_role=by_role,
        pending_users=by_role.get(PENDING, 0),
        inactive_users=await users.count_inactive(),
        vector_store=vector_store,
    )


def _dashboard_endpoint(slug: str, role: str):
    async def endpoint(
        current_user: CurrentUser = Depends(require_role(role)),
        db_session: AsyncSession = Depends(get_db_session),
        vector_store_service: QdrantVectorStoreService = Depends(get_vector_store_service),
    ) -> DashboardResponse:
        admin = await _admin_overview(db_session, vector_store_service) if role == ADMIN else None
        return DashboardResponse(
            dashboard=slug,
            username=current_user.username,
            role=current_user.role,
            name=current_user.name,
            admin=admin,
        )

    endpoint.__name__ = f"dashboard_{slug.replace('-', '_')}"
    return endpoint


for _slug, _role in DASHBOARD_ROLES.items():
    router.add_api_route(
        f"/dashboards/{_slug}",
        _dashboard_endpoint(_slug, _role),
        methods=["GET"],
        response_model=DashboardResponse,
    )


# --- Projects ---------------------------------------------------------------------------
# Only managers create projects and see the full project list. Site engineers and contractors
# work with the projects they are a member of (GET /projects/me); admins see no project data.
require_project_admin = require_roles(*PROJECT_ADMIN_ROLES)


@router.get("/projects", response_model=list[ProjectResponse])
async def list_all_projects(
    _: CurrentUser = Depends(require_project_admin),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[ProjectResponse]:
    projects = await ProjectRepository(db_session).list_projects()
    response = [_project_response(project) for project in projects]
    await refresh_progress_statuses([project.id for project in projects], db_session)  # see record_progress_status
    return response


require_project_deleter = require_roles(*PROJECT_DELETER_ROLES)


async def _project_to_delete(project_id: uuid.UUID, db_session: AsyncSession) -> Project:
    project = await ProjectRepository(db_session).get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return project


@router.get("/projects/{project_id}/deletion-summary", response_model=ProjectDeletionSummaryResponse)
async def get_project_deletion_summary(
    project_id: uuid.UUID,
    _: CurrentUser = Depends(require_project_deleter),
    db_session: AsyncSession = Depends(get_db_session),
) -> ProjectDeletionSummaryResponse:
    """What deleting the project would remove (managers only)."""
    project = await _project_to_delete(project_id, db_session)
    counts = await ProjectDeletionRepository(db_session).summary(project.id)
    return ProjectDeletionSummaryResponse(project_id=str(project.id), project_code=project.project_code, project_name=project.name, counts=counts)


@router.delete("/projects/{project_id}", response_model=DeletedProjectResponse)
async def delete_project(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_project_deleter),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> DeletedProjectResponse:
    """Delete the project and ALL its data in one transaction (managers only). The stored files
    and the project records are removed only after the commit; a failure there is logged."""
    project = await _project_to_delete(project_id, db_session)
    code, deleted_id = project.project_code, str(project.id)
    try:
        counts, documents = await ProjectDeletionRepository(db_session).delete(project.id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Project not found.") from None
    except Exception:
        logger.exception("Deleting project %s (%s) failed; nothing was removed", code, deleted_id)
        raise HTTPException(status_code=500, detail="The project could not be deleted. Nothing was removed; please try again.") from None

    for document in documents:
        if document.storage_key:
            try:
                await document_storage.delete(document.storage_key)
            except Exception as error:
                logger.warning("Stored file %s of deleted project %s could not be removed: %s", document.storage_key, code, error)
    index.changed(deleted_id)  # the project no longer exists: its records are removed
    logger.info(
        "Project %s (%s) deleted by %s at %s: %s", code, deleted_id, current_user.username,
        datetime.now(timezone.utc).isoformat(), ", ".join(f"{name} {count}" for name, count in counts.items()),
    )
    await audit.record(db_session, audit.PROJECT_DELETED, current_user, target_type="project", target_id=deleted_id, details={"project_code": code, **counts})
    return DeletedProjectResponse(deleted=deleted_id, project_code=code, counts=counts)


@router.post("/projects", response_model=ProjectResponse, status_code=201)
async def create_project(
    payload: CreateProjectRequest,
    current_user: CurrentUser = Depends(require_project_admin),
    db_session: AsyncSession = Depends(get_db_session),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> ProjectResponse:
    _check_location_editor(current_user, payload.latitude, payload.longitude)
    # The manager who creates the project is its first member (they add only the others).
    creator = await _signed_in_account(current_user, db_session)
    projects = ProjectRepository(db_session)
    try:
        project = await projects.create_project(
            project_code=payload.project_code,
            name=payload.name,
            location=payload.location,
            start_date=payload.start_date,
            end_date=payload.end_date,
            latitude=payload.latitude,
            longitude=payload.longitude,
            status=payload.status,
            creator_id=creator.id,
        )
    except IntegrityError as error:
        await db_session.rollback()
        raise _project_create_error(error) from None

    index.changed(project.id)
    await audit.record(db_session, audit.PROJECT_CREATED, current_user, target_type="project", target_id=project.id, details={"project_code": project.project_code})
    return _project_response(project)


DUPLICATE_PROJECT_CODE = "A project with this project code already exists."


def _project_create_error(error: IntegrityError) -> HTTPException:
    """409 only for a duplicate project code; any other constraint is logged and is a 500."""
    if violates_unique(error, "uq_projects_project_code", "projects.project_code"):
        return HTTPException(status_code=409, detail=DUPLICATE_PROJECT_CODE)
    logger.error("Project could not be created: %s", error.orig)
    return HTTPException(status_code=500, detail="The project could not be created.")


def _check_location_editor(current_user: CurrentUser, latitude: float | None, longitude: float | None) -> None:
    """Coordinates sent with a new project are a location: only PROJECT_LOCATION_EDITOR_ROLES."""
    if (latitude is not None or longitude is not None) and current_user.role not in PROJECT_LOCATION_EDITOR_ROLES:
        raise HTTPException(status_code=403, detail="Only a manager can set the project location.")


def _project_response(project: Project) -> ProjectResponse:
    return ProjectResponse(
        id=str(project.id),
        project_code=project.project_code,
        name=project.name,
        location=project.location,
        latitude=project.latitude,
        longitude=project.longitude,
        start_date=project.start_date,
        end_date=project.end_date,
        status=project.status,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


# --- Project members ------------------------------------------------------------------
# Managers see and manage the members of every project. Site engineers and contractors see
# the members of the projects they belong to but never change them. Admins and pending users
# have no project access at all.

require_member_manager = require_roles(*PROJECT_MEMBER_MANAGER_ROLES)


def _member_response(member: ProjectMember, user: User) -> ProjectMemberResponse:
    return ProjectMemberResponse(
        user_id=str(user.id),
        username=user.username,
        name=user.name,
        email=user.email,
        role=user.role,
        assigned_at=member.assigned_at,
    )


async def _signed_in_account(current_user: CurrentUser, db_session: AsyncSession) -> User:
    user = await UserRepository(db_session).get_by_username(current_user.username)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    return user


async def _accessible_project(
    project_id: uuid.UUID, current_user: CurrentUser, db_session: AsyncSession
) -> Project:
    """Return the project if this user may see it, otherwise 404.

    "Does not exist" and "not your project" get the same answer, so project IDs cannot
    be probed.
    """
    projects = ProjectRepository(db_session)
    project = await projects.get_project(project_id)
    if project is not None and current_user.role not in PROJECT_ADMIN_ROLES:
        user = await _signed_in_account(current_user, db_session)
        if await projects.get_member(project.id, user.id) is None:
            project = None
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return project


# Declared before the /projects/{project_id}/... routes so "me" is never read as an ID.
@router.get("/projects/me", response_model=list[ProjectResponse])
async def list_my_projects(
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[ProjectResponse]:
    user = await _signed_in_account(current_user, db_session)
    projects = await ProjectRepository(db_session).list_projects_for_user(user.id)
    response = [_project_response(project) for project in projects]
    await refresh_progress_statuses([project.id for project in projects], db_session)  # see record_progress_status
    return response


@router.get("/projects/{project_id}/members", response_model=list[ProjectMemberResponse])
async def list_project_members(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[ProjectMemberResponse]:
    project = await _accessible_project(project_id, current_user, db_session)
    members = await ProjectRepository(db_session).list_members(project.id)
    return [_member_response(member, user) for member, user in members]


@router.get(
    "/projects/{project_id}/assignable-users", response_model=list[AssignableUserResponse]
)
async def list_assignable_users(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_member_manager),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[AssignableUserResponse]:
    """Users who may be added to the project: same access as adding a member."""
    project = await _accessible_project(project_id, current_user, db_session)
    users = await ProjectRepository(db_session).list_assignable_users(project.id)
    return [
        AssignableUserResponse(
            user_id=str(user.id), username=user.username, name=user.name, email=user.email, role=user.role
        )
        for user in users
    ]


@router.post(
    "/projects/{project_id}/members", response_model=ProjectMemberResponse, status_code=201
)
async def add_project_member(
    project_id: uuid.UUID,
    payload: AddProjectMemberRequest,
    current_user: CurrentUser = Depends(require_member_manager),
    db_session: AsyncSession = Depends(get_db_session),
) -> ProjectMemberResponse:
    project = await _accessible_project(project_id, current_user, db_session)

    user = await UserRepository(db_session).get_by_id(payload.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if not user.is_active:
        raise HTTPException(status_code=400, detail="This user's account is deactivated.")
    if user.role == PENDING:
        raise HTTPException(
            status_code=400,
            detail="This user is waiting for approval and cannot be assigned to a project.",
        )
    if user.role == ADMIN:
        raise HTTPException(status_code=400, detail="Administrators manage accounts only and cannot be project members.")

    projects = ProjectRepository(db_session)
    duplicate = HTTPException(status_code=409, detail="This user is already a member of this project.")
    if await projects.get_member(project.id, user.id) is not None:
        raise duplicate
    try:
        member = await projects.add_member(project.id, user.id)
    except IntegrityError as error:
        await db_session.rollback()
        if violates_unique(error, "uq_project_members_project_user", "project_members.project_id", "project_members.user_id"):
            raise duplicate from None  # the same user was added by another request at the same moment
        logger.error("Member could not be added to project %s: %s", project.id, error.orig)
        raise HTTPException(status_code=500, detail="The member could not be added.") from None
    await audit.record(
        db_session, audit.MEMBERS_CHANGED, current_user, target_type="project", target_id=project.id,
        details={"project_code": project.project_code, "added": user.username, "role": user.role},
    )
    return _member_response(member, user)


@router.delete(
    "/projects/{project_id}/members/{user_id}", response_model=RemovedProjectMemberResponse
)
async def remove_project_member(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_member_manager),
    db_session: AsyncSession = Depends(get_db_session),
) -> RemovedProjectMemberResponse:
    project = await _accessible_project(project_id, current_user, db_session)
    projects = ProjectRepository(db_session)
    member = await projects.get_member(project.id, user_id)
    if member is None:
        raise HTTPException(status_code=404, detail="This user is not a member of this project.")
    # Only the membership is removed; the user account stays.
    removed = await UserRepository(db_session).get_by_id(user_id)
    await projects.remove_member(member)
    await audit.record(
        db_session, audit.MEMBERS_CHANGED, current_user, target_type="project", target_id=project.id,
        details={"project_code": project.project_code, "removed": removed.username if removed else str(user_id)},
    )
    return RemovedProjectMemberResponse(project_id=str(project.id), user_id=str(user_id))


# --- Project documents ----------------------------------------------------------------
# A project document (for now only the PERT-CPM baseline, uploaded by a manager) is stored
# unchanged as the original file and is not indexed. A PERT-CPM's schedule is read from it
# right after the upload (.xlsx/.csv; _auto_import_schedule). Only a role allowed
# for the document type may upload it (checked here, whatever the frontend sends), to a
# project they may open. It is a project file: not listed or deletable in the document workspace.


@router.post(
    "/projects/{project_id}/documents", response_model=ProjectDocumentResponse, status_code=201
)
async def upload_project_document(
    project_id: uuid.UUID,
    document_type: str = Form(...),
    file: UploadFile = File(...),
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> ProjectDocumentResponse:
    uploader_roles = PROJECT_DOCUMENT_UPLOADERS.get(document_type)
    if uploader_roles is None:
        raise HTTPException(status_code=422, detail="Unknown document type.")
    if current_user.role not in uploader_roles:
        raise HTTPException(status_code=403, detail="You do not have permission to do that.")

    project = await _accessible_project(project_id, current_user, db_session)

    # A project has one PERT-CPM baseline; an existing one is never replaced by an upload.
    documents = DocumentMetadataRepository(db_session)
    if await documents.get_project_document(project.id, document_type) is not None:
        raise HTTPException(
            status_code=409,
            detail="This project already has a PERT-CPM baseline. Upload later changes as a revision.",
        )

    filename, file_ext, content = await _read_valid_upload(file)

    file_id = uuid.uuid4()
    storage_key = f"{document_type}/{file_id}.{file_ext}"
    await document_storage.save(storage_key, content)
    try:
        document = await documents.create_project_document(
            file_id=file_id,
            filename=filename,
            user_id=current_user.username,
            project_id=project.id,
            document_type=document_type,
            storage_key=storage_key,
            size_bytes=len(content),
        )
    except Exception:
        # Never keep a stored file without its metadata row.
        await db_session.rollback()
        await document_storage.delete(storage_key)
        raise
    response = ProjectDocumentResponse(
        file_id=str(document.file_id),
        filename=document.filename,
        project_id=str(project.id),
        project_code=project.project_code,
        project_name=project.name,
        document_type=document_type,
        size_bytes=len(content),
        uploaded_by=current_user.username,
        upload_date=document.upload_date,
    )
    if document_type == PERT_CPM:
        response.schedule_import = await _auto_import_schedule(project.id, project.start_date, filename, content, current_user.username, db_session)
        index.changed(project.id)
        await audit.record(
            db_session, audit.PERT_CPM_UPLOADED, current_user, target_type="project", target_id=project.id,
            details={"project_code": project.project_code, "filename": filename, "kind": "baseline"},
        )
    return response


def _pert_cpm_baseline(document: DocumentMetadata) -> PertCpmBaseline:
    return PertCpmBaseline(
        file_id=str(document.file_id),
        filename=document.filename,
        content_type=media_type_for(document.storage_key or ""),
        size_bytes=document.size_bytes or 0,
        uploaded_by=document.user_id,
        upload_date=document.upload_date,
    )


# Declared after GET /projects/me, so "me" is never read as a project ID.
@router.get("/projects/{project_id}", response_model=ProjectDetailResponse)
async def get_project_detail(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ProjectDetailResponse:
    """One project and its PERT-CPM baseline, for anyone who may see the project."""
    project = await _accessible_project(project_id, current_user, db_session)
    baseline = await DocumentMetadataRepository(db_session).get_project_document(project.id, PERT_CPM)
    return ProjectDetailResponse(
        **_project_response(project).model_dump(),
        pert_cpm=_pert_cpm_baseline(baseline) if baseline is not None else None,
    )


@router.get("/projects/{project_id}/pert-cpm/file")
async def get_pert_cpm_file(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
) -> Response:
    """The project's original PERT-CPM file, byte for byte (PDF and images open in the browser)."""
    project = await _accessible_project(project_id, current_user, db_session)
    baseline = await DocumentMetadataRepository(db_session).get_project_document(project.id, PERT_CPM)
    if baseline is None or not baseline.storage_key:
        raise HTTPException(status_code=404, detail="This project has no PERT-CPM baseline yet.")
    content = await document_storage.load(baseline.storage_key)
    if content is None:
        logger.error("Stored PERT-CPM file is missing for document %s", baseline.file_id)
        raise HTTPException(status_code=404, detail="The PERT-CPM file could not be found.")
    return _stored_file_response(content, baseline.storage_key, baseline.filename)


# --- Project location and weather -------------------------------------------------------
# Everything uses the PROJECT's stored coordinates, never the user's device location.
# Anyone who may see the project sees its forecast; only a manager may set its location
# (PROJECT_LOCATION_EDITOR_ROLES). Coordinates are never guessed: an address search only
# suggests places, and nothing is saved until the user confirms one.

require_location_editor = require_roles(*PROJECT_LOCATION_EDITOR_ROLES)


@router.get("/projects/{project_id}/weather", response_model=ProjectWeatherResponse)
async def get_project_weather(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
    weather_client: OpenMeteoClient = Depends(get_weather_client),
) -> ProjectWeatherResponse:
    """The 7-day forecast at the project's coordinates (Open-Meteo, or MET Norway when it
    fails), with weather notes."""
    project = await _accessible_project(project_id, current_user, db_session)
    if project.latitude is None or project.longitude is None:
        return ProjectWeatherResponse(status="no-coordinates")  # the weather service is not called
    try:
        # When a refresh fails, the last forecast fetched for this place is shown (stale, with
        # its time); 503 only when there is no forecast at all.
        cached = await weather_client.forecast_or_last(project.latitude, project.longitude, max_age=weather_client.cache_seconds)
    except WeatherUnavailableError as error:
        logger.warning("Weather forecast unavailable for project %s: %s", project.id, error)
        raise HTTPException(
            status_code=503, detail="The weather forecast could not be loaded right now. Please try again later."
        ) from None
    if cached.stale:
        logger.warning("Weather refresh failed for project %s; showing the forecast fetched at %s", project.id, cached.fetched_at.isoformat())
    forecast = cached.forecast
    show_notes = current_user.role in WEATHER_ADVISORY_ROLES
    now = raining_now(forecast.current) if show_notes and not cached.stale else None
    notes = ([now] if now else []) + (weather_advisories(forecast.daily) if show_notes else [])
    activities = await _scheduled_activities(project, db_session) if show_notes else []
    return ProjectWeatherResponse(
        status="ok",
        latitude=project.latitude,
        longitude=project.longitude,
        timezone=forecast.timezone,
        units=forecast.units,
        current=asdict(forecast.current) if forecast.current else None,
        daily=[asdict(day) for day in forecast.daily],
        advisories=[asdict(note) for note in notes] if show_notes else None,
        activities_at_risk=[asdict(item) for item in activities_at_risk(notes, activities)] if show_notes else None,
        has_schedule=bool(activities) if show_notes else None,
        missing_project_data=missing_project_data(bool(activities)) if show_notes else [],
        fetched_at=cached.fetched_at,
        stale=cached.stale,
        **_weather_source(cached.provider),
    )


_NOT_LOADED = object()


async def _scheduled_activities(project: Project, db_session: AsyncSession, progress: Any = _NOT_LOADED) -> list[ScheduledActivity]:
    """The project's imported PERT-CPM activities for the weather notes, marked complete at 100%
    actual progress as of today (Manila). Without progress the activities are all kept. The
    Alerts pass the progress they already computed (or None) so it is not computed twice."""
    rows = await ProjectActivityRepository(db_session).list_for_project(project.id)
    if not rows:
        return []
    complete: set[str] = set()
    try:
        if progress is _NOT_LOADED:
            progress, _, _ = await load_project_progress(project, db_session, local_time.today())
        if progress is not None:
            complete = {item.code for item in progress.activities if item.completed_on is not None or item.actual_percent >= 100}
    except Exception as error:
        logger.warning("Progress of project %s could not be computed for the weather notes: %s", project.id, error)
    return [
        ScheduledActivity(row.code, row.description, row.planned_start, row.planned_finish, row.work_setting, row.is_critical, row.code in complete)
        for row in rows
    ]


@router.get("/projects/{project_id}/geocode", response_model=GeocodeResponse)
async def geocode_project_address(
    project_id: uuid.UUID,
    q: str | None = None,
    current_user: CurrentUser = Depends(require_location_editor),
    db_session: AsyncSession = Depends(get_db_session),
    geocoding_client: NominatimClient = Depends(get_geocoding_client),
) -> GeocodeResponse:
    """Places matching an address (the project's own location when none is given)."""
    project = await _accessible_project(project_id, current_user, db_session)
    query = " ".join((q if q is not None else project.location).split())
    if not 3 <= len(query) <= 300:
        raise HTTPException(status_code=422, detail="Enter an address of 3 to 300 characters.")
    try:
        places = await geocoding_client.search(query)
    except GeocodingUnavailableError as error:
        logger.warning("Address search unavailable for project %s: %s", project.id, error)
        raise HTTPException(
            status_code=503, detail="The address search is unavailable right now. Place the marker on the map instead."
        ) from None
    return GeocodeResponse(
        query=query,
        results=[GeocodePlace(display_name=p.display_name, latitude=p.latitude, longitude=p.longitude) for p in places],
    )


@router.patch("/projects/{project_id}/location", response_model=ProjectResponse)
async def update_project_location(
    project_id: uuid.UUID,
    payload: UpdateProjectLocationRequest,
    current_user: CurrentUser = Depends(require_location_editor),
    db_session: AsyncSession = Depends(get_db_session),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> ProjectResponse:
    """Save the location the manager placed on the map."""
    project = await _accessible_project(project_id, current_user, db_session)
    project = await ProjectRepository(db_session).update_location(
        project, latitude=round(payload.latitude, 6), longitude=round(payload.longitude, 6)
    )
    index.changed(project.id)
    return _project_response(project)


# --- PERT-CPM revisions ------------------------------------------------------------------
# A manager uploads a revised PERT-CPM (verified with the contractor outside the system) as a
# NEW stored file; the original baseline is never replaced and no file is read. Only a manager
# (also the uploader), or a site engineer who is a member of the project, can review a
# revision, and only their explicit "confirmed significant" decision records a plan change:
# it alerts the managers and notifies the project's contractors.

require_revision_uploader = require_roles(*REVISION_UPLOADER_ROLES)
require_plan_reviewer = require_roles(*PLAN_REVIEWER_ROLES)
_REVISION_STATUS_LABELS = {
    "pending_review": "Awaiting review",
    "confirmed_significant": "Reviewed: significant plan change confirmed",
    "not_significant": "Reviewed: not a significant change",
}


def _revision_response(revision: PertCpmRevision, document: DocumentMetadata) -> PertCpmRevisionResponse:
    return PertCpmRevisionResponse(
        id=str(revision.id),
        revision_number=revision.revision_number,
        file_id=str(document.file_id),
        filename=document.filename,
        content_type=media_type_for(document.storage_key) if document.storage_key else "application/octet-stream",
        size_bytes=document.size_bytes or 0,
        change_summary=revision.change_summary,
        submitted_by=revision.submitted_by,
        submitted_at=revision.submitted_at,
        review_status=revision.review_status,
        reviewed_by=revision.reviewed_by,
        reviewed_at=revision.reviewed_at,
        review_note=revision.review_note,
    )


@router.get("/projects/{project_id}/pert-cpm/revisions", response_model=list[PertCpmRevisionResponse])
async def list_pert_cpm_revisions(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[PertCpmRevisionResponse]:
    project = await _accessible_project(project_id, current_user, db_session)
    rows = await PertCpmRevisionRepository(db_session).list_for_project(project.id)
    return [_revision_response(revision, document) for revision, document in rows]


@router.post("/projects/{project_id}/pert-cpm/revisions", response_model=PertCpmRevisionResponse, status_code=201)
async def upload_pert_cpm_revision(
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    change_summary: str | None = Form(default=None),
    current_user: CurrentUser = Depends(require_revision_uploader),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
) -> PertCpmRevisionResponse:
    """A revised PERT-CPM uploaded by a manager; it awaits review."""
    project = await _accessible_project(project_id, current_user, db_session)
    if await DocumentMetadataRepository(db_session).get_project_document(project.id, PERT_CPM) is None:
        raise HTTPException(status_code=409, detail="Upload the original PERT-CPM for this project before a revision.")
    summary = " ".join((change_summary or "").split()) or None
    if summary is not None and len(summary) > 2000:
        raise HTTPException(status_code=422, detail="The summary of changes can be at most 2000 characters.")
    filename, file_ext, content = await _read_valid_upload(file)

    revisions = PertCpmRevisionRepository(db_session)
    number = await revisions.next_number(project.id)
    file_id = uuid.uuid4()
    storage_key = f"{PERT_CPM}/{file_id}.{file_ext}"
    await document_storage.save(storage_key, content)
    document = DocumentMetadata(
        file_id=file_id, filename=filename, user_id=current_user.username, project_id=project.id,
        document_type=PERT_CPM, storage_key=storage_key, size_bytes=len(content),
    )
    revision = PertCpmRevision(
        project_id=project.id, document_id=file_id, revision_number=number, change_summary=summary,
        submitted_by=current_user.username, review_status="pending_review",
    )
    try:
        revision = await revisions.create(document, revision)
    except IntegrityError as error:
        # Nothing was saved, so the stored file goes too.
        await document_storage.delete(storage_key)
        if violates_unique(error, "uq_pert_cpm_revisions_project_number", "pert_cpm_revisions.project_id", "pert_cpm_revisions.revision_number"):
            raise HTTPException(status_code=409, detail="Another revision was uploaded at the same time. Please try again.") from None
        logger.error("Revision could not be saved for project %s: %s", project.id, error.orig)
        raise HTTPException(status_code=500, detail="The revision could not be uploaded.") from None
    except Exception:
        await document_storage.delete(storage_key)
        raise
    await db_session.refresh(document)
    await audit.record(
        db_session, audit.PERT_CPM_UPLOADED, current_user, target_type="project", target_id=project.id,
        details={"project_code": project.project_code, "filename": filename, "kind": "revision", "revision_number": number},
    )
    return _revision_response(revision, document)


@router.get("/projects/{project_id}/pert-cpm/revisions/{revision_id}/file")
async def get_pert_cpm_revision_file(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
) -> Response:
    project = await _accessible_project(project_id, current_user, db_session)
    found = await PertCpmRevisionRepository(db_session).get(project.id, revision_id)
    if found is None or not found[1].storage_key:
        raise HTTPException(status_code=404, detail="Revision not found.")
    document = found[1]
    content = await document_storage.load(document.storage_key)
    if content is None:
        logger.error("Stored PERT-CPM revision file is missing for document %s", document.file_id)
        raise HTTPException(status_code=404, detail="The revision file could not be found.")
    return _stored_file_response(content, document.storage_key, document.filename)


@router.post("/projects/{project_id}/pert-cpm/revisions/{revision_id}/review", response_model=PertCpmRevisionResponse)
async def review_pert_cpm_revision(
    project_id: uuid.UUID,
    revision_id: uuid.UUID,
    payload: ReviewRevisionRequest,
    current_user: CurrentUser = Depends(require_plan_reviewer),
    db_session: AsyncSession = Depends(get_db_session),
) -> PertCpmRevisionResponse:
    """Record the review of a revision once: a manager, or a site engineer on their own project."""
    project = await _accessible_project(project_id, current_user, db_session)
    revisions = PertCpmRevisionRepository(db_session)
    found = await revisions.get(project.id, revision_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Revision not found.")
    revision, document = found
    already = HTTPException(status_code=409, detail="This revision has already been reviewed.")
    if revision.review_status != "pending_review":
        raise already
    try:
        reviewed = await revisions.record_review(revision, decision=payload.decision, note=payload.note, reviewer=current_user.username)
    except IntegrityError as error:
        # The plan-change alert or a contractor's notice already exists: the revision was
        # reviewed by another request at the same moment.
        if violates_unique(error, "uq_manager_alerts_dedupe_key", "manager_alerts.dedupe_key") or violates_unique(
            error, "uq_contractor_notifications_revision_recipient",
            "contractor_notifications.revision_id", "contractor_notifications.recipient_id",
        ):
            raise already from None
        logger.error("Review of revision %s could not be saved: %s", revision.id, error.orig)
        raise HTTPException(status_code=500, detail="The review could not be saved.") from None
    if reviewed is None:
        raise already
    return _revision_response(reviewed, document)


# --- Main dashboard: alerts and contractor notifications ---------------------------------
# Alerts are for managers, site engineers and contractors; notifications (letters) for
# contractors only. Admins and pending users are refused by the role check before any query
# runs. Managers get alerts for every project, the others for the projects they are members
# of; site engineers and contractors see of the stored PERT-CPM alerts only the confirmed
# plan changes. Notifications cover only letters addressed to the signed-in contractor on
# projects they are still a member of (they stay the history; the Alerts show conditions now).

require_alert_user = require_roles(*ALERT_ROLES)
require_notification_user = require_roles(*NOTIFICATION_ROLES)
require_letter_sender = require_roles(*LETTER_SENDER_ROLES)


def _alert_response(alert: ManagerAlert, project: Project, document: DocumentMetadata | None, revision: PertCpmRevision | None) -> ManagerAlertResponse:
    source = AlertSourceResponse(
        file_id=str(document.file_id) if document else None,
        filename=document.filename if document else None,
        revision_id=str(revision.id) if revision else None,
        revision_number=revision.revision_number if revision else None,
    )
    common = dict(id=str(alert.id), kind=alert.kind, project_id=str(project.id), project_name=project.name, project_code=project.project_code, source=source)
    if alert.kind == "plan_change_confirmed" and revision is not None:
        return ManagerAlertResponse(
            **common,
            title=f"Significant plan change confirmed (PERT-CPM revision {revision.revision_number})",
            event_date=revision.reviewed_at or alert.created_at,
            status=f"Confirmed by {revision.reviewed_by}" if revision.reviewed_by else "Confirmed",
            detail=revision.review_note,
            actor=revision.reviewed_by,
        )
    if revision is not None:
        return ManagerAlertResponse(
            **common,
            title=f"Revised PERT-CPM uploaded (revision {revision.revision_number})",
            event_date=alert.created_at,
            status=_REVISION_STATUS_LABELS.get(revision.review_status, revision.review_status),
            detail=revision.change_summary,
            actor=revision.submitted_by,
        )
    return ManagerAlertResponse(
        **common,
        title="PERT-CPM uploaded (original baseline)",
        event_date=alert.created_at,
        status="New file uploaded; this is the project's original baseline",
        detail=None,
        actor=document.user_id if document else None,
    )


# The Alerts wait at most this long for the projects' forecasts; a forecast still loading after
# that is reported unavailable for this load (its fetch finishes and fills the cache).
ALERT_WEATHER_BUDGET_SECONDS = 12.0
# Projects that no longer get slippage or weather alerts.
_ALERT_INACTIVE_STATUSES = ("completed", "cancelled")
_NO_ALERT_SOURCE = AlertSourceResponse(file_id=None, filename=None, revision_id=None, revision_number=None)
# Order in the list: the most urgent first.
_ALERT_RANK = {"slippage_critical": 0, "weather_storm": 1, "weather_heat": 2, "slippage_behind": 3, "plan_change_confirmed": 4, "pert_cpm_uploaded": 5}


async def _alert_projects(current_user: CurrentUser, db_session: AsyncSession) -> list[Project]:
    """Every project for a manager; the user's own projects for a site engineer or contractor."""
    repository = ProjectRepository(db_session)
    if current_user.role in PROJECT_ADMIN_ROLES:
        return await repository.list_projects()
    user = await _signed_in_account(current_user, db_session)
    return await repository.list_projects_for_user(user.id)


def _consume_late_result(task: asyncio.Task) -> None:
    if not task.cancelled():
        task.exception()  # retrieved, so a late failure is not logged as unhandled


async def _alert_forecasts(projects: list[Project], weather_client: OpenMeteoClient) -> dict[tuple[float, float], CachedForecast | None]:
    """The forecast of each distinct location (projects at the same place share one), fetched
    in parallel within ALERT_WEATHER_BUDGET_SECONDS; None where it is unavailable."""
    max_age = get_settings().weather_alert_cache_minutes * 60
    keys = {weather_client.location_key(project.latitude, project.longitude) for project in projects}
    tasks = {key: asyncio.ensure_future(weather_client.forecast_or_last(*key, max_age=max_age)) for key in keys}
    if not tasks:
        return {}
    done, _ = await asyncio.wait(tasks.values(), timeout=ALERT_WEATHER_BUDGET_SECONDS)
    results: dict[tuple[float, float], CachedForecast | None] = {}
    for key, task in tasks.items():
        results[key] = None
        if task not in done:
            task.add_done_callback(_consume_late_result)
            logger.warning("Weather forecast for the Alerts at %s took too long", key)
        elif task.exception() is not None:
            logger.warning("Weather forecast for the Alerts unavailable at %s: %s", key, task.exception())
        else:
            results[key] = task.result()
    return results


def _project_fields(project: Project) -> dict:
    return dict(project_id=str(project.id), project_name=project.name, project_code=project.project_code)


def _slippage_alert(project: Project, progress: ProjectProgress | None, verified: int, latest: date | None, now: datetime) -> ManagerAlertResponse | None:
    """Behind (-5 or worse) or critical (-15 or worse), as on the progress card."""
    kind = slippage_alert_kind(progress)
    if kind is None or progress is None:
        return None
    if progress.swa is None:
        detail = "No SWA uploaded yet: the actual progress comes only from the SWA the Manager uploads."
    else:
        detail = f"Actual: the SWA as of {progress.swa.as_of.isoformat()}; it is held until the next SWA is uploaded."
    return ManagerAlertResponse(
        id=f"slippage:{project.id}", kind=kind, title=SLIPPAGE_TITLES[kind], **_project_fields(project),
        event_date=now, source=_NO_ALERT_SOURCE, status=status_message(progress), detail=detail, actor=None,
        slippage=SlippageAlertResponse(
            as_of=progress.as_of, planned_percent=progress.planned_percent, actual_percent=progress.actual_percent,
            slippage=progress.slippage, latest_verified_date=latest, verified_logbooks=verified,
            latest_swa_date=progress.swa.as_of if progress.swa is not None else None,
        ),
    )


def _weather_alert(project: Project, found: SevereWeather, cached: CachedForecast, activities: list[ScheduledActivity]) -> ManagerAlertResponse | None:
    day = next((item for item in cached.forecast.daily if item.date == found.date), None)
    try:
        when = datetime.combine(date.fromisoformat(found.date), datetime.min.time(), tzinfo=local_time.MANILA)
    except ValueError:
        return None
    if day is None:
        return None
    fetched = cached.fetched_at.astimezone(local_time.MANILA).strftime("%Y-%m-%d %H:%M")
    status = f"Forecast for {found.date}" + (f" (the latest update failed; forecast fetched {fetched})" if cached.stale else "")
    return ManagerAlertResponse(
        id=f"{found.kind}:{project.id}:{found.date}", kind=found.kind, title=found.title, **_project_fields(project),
        event_date=when, source=_NO_ALERT_SOURCE, status=status, detail="; ".join(found.conditions), actor=None,
        weather=WeatherAlertResponse(
            forecast_date=found.date, conditions=list(found.conditions), weather_code=day.weather_code,
            temperature_max=day.temperature_max, apparent_temperature_max=day.apparent_temperature_max,
            precipitation_sum=day.precipitation_sum, wind_speed_max=day.wind_speed_max, wind_gusts_max=day.wind_gusts_max,
            activities=[asdict(item) for item in activities_at_risk([found.as_note()], activities)],
            has_schedule=bool(activities), fetched_at=cached.fetched_at, stale=cached.stale,
        ),
    )


def _alert_order(alert: ManagerAlertResponse) -> tuple:
    if alert.slippage is not None:
        within: Any = alert.slippage.slippage  # the worst first
    elif alert.weather is not None:
        within = alert.weather.forecast_date  # the soonest first
    else:
        within = -alert.event_date.timestamp()  # the newest first
    return (_ALERT_RANK[alert.kind], within, alert.project_name.lower())


@router.get("/alerts", response_model=AlertsResponse)
async def list_alerts(
    current_user: CurrentUser = Depends(require_alert_user),
    db_session: AsyncSession = Depends(get_db_session),
    weather_client: OpenMeteoClient = Depends(get_weather_client),
) -> AlertsResponse:
    """The main dashboard's Alerts: slippage and severe weather now (worked out on each load,
    never stored) and the stored PERT-CPM alerts, each with its project."""
    projects = await _alert_projects(current_user, db_session)
    is_manager = current_user.role in PROJECT_ADMIN_ROLES
    rows = await ManagerAlertRepository(db_session).list_alerts(None if is_manager else [project.id for project in projects])
    alerts = [_alert_response(*row) for row in rows if is_manager or row[0].kind == "plan_change_confirmed"]

    active = [project for project in projects if project.status not in _ALERT_INACTIVE_STATUSES]
    located = [project for project in active if project.latitude is not None and project.longitude is not None]
    located_ids = {project.id for project in located}
    forecasts = await _alert_forecasts(located, weather_client)
    unavailable: list[WeatherUnavailableResponse] = []
    now, today = local_time.now_utc(), local_time.today()
    for project in active:
        try:
            progress, verified, latest = await load_project_progress(project, db_session, today)
        except Exception as error:
            await db_session.rollback()
            logger.warning("Progress of project %s could not be computed for the Alerts: %s", project.id, error)
            progress, verified, latest = None, 0, None
        slippage = _slippage_alert(project, progress, verified, latest, now)
        if slippage is not None:
            alerts.append(slippage)
        if project.id not in located_ids:
            continue  # no coordinates: no forecast to check
        cached = forecasts.get(weather_client.location_key(project.latitude, project.longitude))
        if cached is None:
            unavailable.append(WeatherUnavailableResponse(**_project_fields(project)))
            continue
        severe = severe_weather(cached.forecast.daily)
        if not severe:
            continue
        activities = await _scheduled_activities(project, db_session, progress)
        alerts.extend(alert for alert in (_weather_alert(project, found, cached, activities) for found in severe) if alert is not None)
    alerts.sort(key=_alert_order)
    return AlertsResponse(alerts=alerts, weather_unavailable=unavailable)


def _notification_response(row: tuple) -> ContractorNotificationResponse:
    notification, letter, project, revision = row
    letter_response = progress_response = plan_change_response = None
    if letter is not None:
        letter_response = NotificationLetterResponse(
            id=str(letter.id), project_id=str(project.id), project_name=project.name, project_code=project.project_code,
            # A memorandum is sent by the office; the manager's username stays in the database only.
            sender=get_settings().eco_office_name if letter.category in DSS_LETTER_CATEGORIES else letter.sender_username,
            category=letter.category, subject=letter.subject, body=letter.body,
            revision_number=revision.revision_number if revision else None, sent_at=letter.sent_at,
        )
    elif notification.kind == "plan_change" and revision is not None:
        plan_change_response = NotificationPlanChangeResponse(
            project_id=str(project.id), project_name=project.name, project_code=project.project_code,
            revision_id=str(revision.id), revision_number=revision.revision_number, reviewed_by=revision.reviewed_by,
            message=notification.message,
        )
    else:
        progress_response = NotificationProgressResponse(
            project_id=str(project.id), project_name=project.name, project_code=project.project_code,
            status=notification.progress_status, message=notification.message,
        )
    return ContractorNotificationResponse(
        id=str(notification.id),
        kind=notification.kind,
        read=notification.read_at is not None,
        read_at=notification.read_at,
        created_at=notification.created_at,
        letter=letter_response,
        progress=progress_response,
        plan_change=plan_change_response,
    )


@router.get("/notifications", response_model=ContractorNotificationsResponse)
async def list_contractor_notifications(
    current_user: CurrentUser = Depends(require_notification_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ContractorNotificationsResponse:
    user = await _signed_in_account(current_user, db_session)
    rows = await LetterRepository(db_session).list_notifications(user.id)
    items = [_notification_response(row) for row in rows]
    return ContractorNotificationsResponse(unread_count=sum(1 for item in items if not item.read), notifications=items)


@router.post("/notifications/{notification_id}/read", response_model=ContractorNotificationResponse)
async def mark_notification_read(
    notification_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_notification_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ContractorNotificationResponse:
    """Mark one of the signed-in contractor's own notifications as read (others are 404)."""
    user = await _signed_in_account(current_user, db_session)
    letters = LetterRepository(db_session)
    row = await letters.get_notification(user.id, notification_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Notification not found.")
    await letters.mark_read(row[0])
    return _notification_response(row)


def _letter_response(letter: ProjectLetter, recipient: User | None, read_at, revision_number: int | None) -> ProjectLetterResponse:
    """recipient is None once the recipient's account was deleted; the letter keeps their username."""
    return ProjectLetterResponse(
        id=str(letter.id), project_id=str(letter.project_id), sender=letter.sender_username,
        recipient_id=str(recipient.id) if recipient else None, recipient_username=letter.recipient_username,
        recipient_name=recipient.name if recipient else None, recipient_deleted=recipient is None,
        category=letter.category, subject=letter.subject, body=letter.body, revision_number=revision_number,
        sent_at=letter.sent_at, read_at=read_at,
    )


async def _revision_numbers(db_session: AsyncSession, project_id: uuid.UUID) -> dict[uuid.UUID, int]:
    return {revision.id: revision.revision_number for revision, _ in await PertCpmRevisionRepository(db_session).list_for_project(project_id)}


@router.get("/projects/{project_id}/letters", response_model=list[ProjectLetterResponse])
async def list_project_letters(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_letter_sender),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[ProjectLetterResponse]:
    """The project's letters: the memoranda sent (Stage 4) and the manual letters sent before
    them. New letters are sent only from the Memoranda (POST .../memoranda/{id}/send)."""
    project = await _accessible_project(project_id, current_user, db_session)
    numbers = await _revision_numbers(db_session, project.id)
    rows = await LetterRepository(db_session).list_for_project(project.id)
    return [
        _letter_response(letter, user, notification.read_at if notification else None, numbers.get(letter.revision_id))
        for letter, user, notification in rows
    ]


# --- DSS documents: the Daily Memo (nine types) and the Catch-up Plan Memorandum (Stage 4) --
# Generated only when a manager asks (services/dss_documents.py, services/daily_memos.py), in the
# background like the logbook matching: the request answers at once with status "generating"
# and the page follows the document until it is a "draft" (or "failed", with a plain-language
# reason). The draft is the letter itself: the manager previews and edits it, then sends it to a
# contractor member as a project letter (category daily_memorandum or catch_up_plan), which
# notifies only that contractor, or discards it. No fact ID, fact or check result is ever shown
# (they are kept for audit). ONLY the manager sees the memoranda; site engineers and admins are
# refused; contractors read the letters sent to them in their notifications.

require_dss_viewer = require_roles(*DSS_VIEWER_ROLES)
require_dss_editor = require_roles(*DSS_EDITOR_ROLES)
DOCUMENT_NOT_FOUND = "Document not found."
DOCUMENT_NOT_GENERATED = "The document could not be generated. Try again."


# One structured-output call per document through its own client: one attempt per call (no
# hidden retries), like the logbook matching. The model is GEMINI_DSS_MODEL (else the chat model)
# with GEMINI_DSS_THINKING_BUDGET (else the model's default thinking).
@lru_cache(maxsize=1)
def get_dss_writer() -> DssWriter:
    settings = get_settings()
    llm = single_attempt_chat_model(model=settings.dss_model, api_key=settings.google_api_key, timeout_seconds=DSS_REQUEST_DEADLINE_SECONDS)
    fallbacks = [
        (model, single_attempt_chat_model(model=model, api_key=settings.google_api_key, timeout_seconds=DSS_REQUEST_DEADLINE_SECONDS))
        for model in settings.gemini_fallback_models_for(settings.dss_model)
    ]
    return DssWriter(llm, model_name=settings.dss_model, thinking_budget=settings.gemini_dss_thinking_budget, fallbacks=fallbacks)


@dataclass(frozen=True)
class DssGeneration:
    """What a background generation needs (it runs after the response, with its own session)."""

    writer: DssWriter
    store: ProjectRecordStore
    embedding_service: ChunkEmbeddingService
    rerank_service: CohereRerankService
    indexer: ProjectIndexer
    session_factory: async_sessionmaker[AsyncSession]
    weather_client: OpenMeteoClient  # the Daily Weather Report's forecast, when its date is today


def get_dss_generation(
    writer: DssWriter = Depends(get_dss_writer),
    store: ProjectRecordStore = Depends(get_project_record_store),
    embedding_service: ChunkEmbeddingService = Depends(get_embedding_service),
    rerank_service: CohereRerankService = Depends(get_rerank_service),
    indexer: ProjectIndexer = Depends(get_project_indexer),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
    weather_client: OpenMeteoClient = Depends(get_weather_client),
) -> DssGeneration:
    return DssGeneration(writer, store, embedding_service, rerank_service, indexer, session_factory, weather_client)


async def _memorandum_header(document: DssDocument, project: Project, db_session: AsyncSession) -> str | None:
    """The letter's head: the contractor's full name only (no username or e-mail); no sender,
    since the letter is signed by the office (_memorandum_closing)."""
    if document.subject is None:
        return None
    recipient = await UserRepository(db_session).get_by_id(document.recipient_id) if document.recipient_id else None
    issued = _aware(document.sent_at or document.generated_at or document.created_at).astimezone(local_time.MANILA).date()
    return letter_header(
        project_name=project.name, project_code=project.project_code,
        recipient_name=recipient.name if recipient is not None else None, has_recipient=document.recipient_username is not None,
        issued=issued, subject=document.subject,
    )


def _memorandum_closing() -> str:
    settings = get_settings()
    return letter_closing(office_name=settings.eco_office_name, official_email=settings.eco_official_email)


def _dss_state(document: DssDocument) -> tuple[str, str | None]:
    """The status shown to the page: a generation with no result for too long is "failed"."""
    if document.status == "generating" and (
        document.started_at is None or datetime.now(timezone.utc) - _aware(document.started_at) > GENERATION_STALE_AFTER
    ):
        return "failed", GENERATION_STOPPED
    return document.status, document.error


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


async def _dss_response(document: DssDocument, project: Project, current_user: CurrentUser, db_session: AsyncSession) -> DssDocumentResponse:
    """The letter only: body is the clean text the manager edits; letter is header and text as
    the contractor receives it (the letter as sent, or a draft's preview). The facts, the cited
    text and the check are never returned (they stay in dss_documents for audit)."""
    status, error = _dss_state(document)
    recipient = await UserRepository(db_session).get_by_id(document.recipient_id) if document.recipient_id else None
    header_text = await _memorandum_header(document, project, db_session) if status in ("draft", "sent") else None
    body = without_citations(document.body) if document.body and status in ("draft", "sent") else None
    sent = await LetterRepository(db_session).get_with_notification(document.letter_id) if document.letter_id else None
    if sent is not None:
        letter, read_at = sent[0].body, sent[1].read_at if sent[1] else None
    else:
        letter = letter_text(header_text, body, _memorandum_closing()) if header_text and body else None
        read_at = None
    title = MEMO_TITLES.get(document.memo_type or "", DSS_TITLES[document.kind]) if document.kind == DAILY_MEMORANDUM else DSS_TITLES[document.kind]
    return DssDocumentResponse(
        id=str(document.id), project_id=str(document.project_id), kind=cast(Any, document.kind), title=title,
        memo_type=cast(Any, document.memo_type), notes=document.notes,
        status=cast(Any, status), error=error, memo_date=document.memo_date, as_of=document.as_of,
        recipient_id=str(document.recipient_id) if document.recipient_id else None, recipient_username=document.recipient_username,
        recipient_name=recipient.name if recipient else None, subject=document.subject, header=header_text,
        body=body, letter=letter, read_at=read_at, model=document.model,
        created_by=document.created_by, created_at=document.created_at, updated_by=document.updated_by, updated_at=document.updated_at,
        generated_at=document.generated_at, sent_by=document.sent_by, sent_at=document.sent_at,
        letter_id=str(document.letter_id) if document.letter_id else None,
        can_edit=current_user.role in DSS_EDITOR_ROLES and status in ("draft", "failed"),
    )


async def _contractor_member(project: Project, recipient_id: uuid.UUID, db_session: AsyncSession) -> User:
    recipient = await UserRepository(db_session).get_by_id(recipient_id)
    if (
        recipient is None
        or recipient.role != CONTRACTOR
        or not recipient.is_active
        or await ProjectRepository(db_session).get_member(project.id, recipient.id) is None
    ):
        raise HTTPException(status_code=422, detail="The recipient must be an active contractor who is a member of this project.")
    return recipient


async def _default_recipient(project: Project, db_session: AsyncSession) -> User | None:
    """The project's contractor when it has exactly one active contractor member."""
    members = [user for _, user in await ProjectRepository(db_session).list_members(project.id) if user.role == CONTRACTOR and user.is_active]
    return members[0] if len(members) == 1 else None


async def _dss_document(project: Project, document_id: uuid.UUID, db_session: AsyncSession) -> DssDocument:
    document = await DssDocumentRepository(db_session).get(project.id, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail=DOCUMENT_NOT_FOUND)
    return document


async def run_dss_generation(document_id: uuid.UUID, started_at: datetime, username: str, generation: DssGeneration) -> None:
    """The background run: the facts (the verified logbook of the date, or the records from the
    retriever with the progress computed as of the document's date), the one AI call and the
    silent check; the letter is stored only if it passes. A failure is stored as "failed" with a
    plain-language reason (the technical one is logged)."""
    async with generation.session_factory() as db_session:
        repository = DssDocumentRepository(db_session)
        document = await db_session.get(DssDocument, document_id)
        if document is None:
            return
        project = await db_session.get(Project, document.project_id)
        user = await UserRepository(db_session).get_by_username(username)
        if project is None:
            return
        memo_type = document.memo_type or SITE_REPORT
        label = f"{document.kind}{'/' + memo_type if document.kind == DAILY_MEMORANDUM else ''} {document.id} of project {project.project_code}"
        try:
            scope = await scope_for_account(user, db_session) if user is not None else RecordScope.nothing()
            retriever = ProjectRecordRetriever(
                store=generation.store, embedding_service=generation.embedding_service, rerank_service=generation.rerank_service,
                scope=scope, indexer=generation.indexer,
            )
            if document.kind == DAILY_MEMORANDUM and document.memo_date is not None and memo_type in PROGRESS_TYPES:
                as_of = document.memo_date
                records = await retriever.for_daily_memorandum(project.id, as_of)
                progress, _, _ = await load_project_progress(project, db_session, as_of)
                result = await generate_daily(
                    generation.writer, DailyInput(project.project_code, as_of, records, progress), label=label, memo_type=memo_type
                )
            elif document.kind == DAILY_MEMORANDUM and document.memo_date is not None:
                as_of = document.memo_date
                records = await retriever.for_memo(memo_type, project.id, as_of)
                forecast = await _memo_forecast(project, as_of, generation.weather_client) if memo_type == WEATHER_REPORT else []
                data = MemoInput(project.project_code, memo_type, as_of, records, notes=document.notes, forecast=forecast)
                result = await generate_memo(generation.writer, data, label=label)
            else:
                as_of = local_time.today()
                records = await retriever.for_catch_up_plan(project.id, with_similar=False)  # no search delay before the AI call
                progress, _, _ = await load_project_progress(project, db_session, as_of)
                activities = await ProjectActivityRepository(db_session).list_for_project(project.id)
                data = CatchUpInput(
                    project.project_code, as_of, records, progress,
                    durations={a.code: a.duration_days for a in activities}, amounts={a.code: a.amount for a in activities},
                )
                result = await generate_catch_up(generation.writer, data, label=label)
            if len(result.body) > LETTER_BODY_MAX - 2000:
                raise NothingToGenerateError("The memorandum is too long to send as a letter.")
        except DssGenerationError as error:
            logger.warning("Generating %s failed: %s", label, error)
            await repository.finish_generation(document_id, started_at=started_at, status="failed", error=error.message)
            return
        except NothingToGenerateError as error:
            logger.info("Generating %s: %s", label, error)
            await repository.finish_generation(document_id, started_at=started_at, status="failed", error=str(error))
            return
        except Exception:
            logger.exception("Generating %s failed", label)
            await db_session.rollback()
            await repository.finish_generation(document_id, started_at=started_at, status="failed", error=DOCUMENT_NOT_GENERATED)
            return
        stored = await repository.finish_generation(
            document_id, started_at=started_at, status="draft", error=None, as_of=as_of,
            subject=subject_for(document.kind, memo_date=document.memo_date, as_of=as_of, memo_type=document.memo_type),
            # The letter is the clean text; the cited text, the facts and the content are kept for audit.
            body=without_citations(result.body), cited_body=result.body,
            facts=[fact_json(fact) for fact in result.facts], content=result.content,
            model=generation.writer.used_model, generated_at=datetime.now(timezone.utc),
        )
        if stored:
            logger.info("Generated %s: %d facts", label, len(result.facts))


async def _memo_forecast(project: Project, memo_date: date, weather_client: OpenMeteoClient) -> list:
    """The project's forecast for the Daily Weather Report, only when its date is today (the
    forecast covers today and the next days, never a past date); [] when it is not available."""
    if memo_date != local_time.today() or project.latitude is None or project.longitude is None:
        return []
    try:
        forecast = await weather_client.forecast(project.latitude, project.longitude)
    except WeatherUnavailableError as error:
        logger.warning("Forecast for the weather report of %s unavailable: %s", project.project_code, error)
        return []
    return [day for day in forecast.daily if day.date >= memo_date.isoformat()]


@router.get("/projects/{project_id}/memoranda", response_model=list[DssDocumentResponse])
async def list_dss_documents(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_dss_viewer),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[DssDocumentResponse]:
    project = await _accessible_project(project_id, current_user, db_session)
    documents = await DssDocumentRepository(db_session).list_for_project(project.id)
    return [await _dss_response(document, project, current_user, db_session) for document in documents]


@router.get("/projects/{project_id}/memoranda/{document_id}", response_model=DssDocumentResponse)
async def get_dss_document(
    project_id: uuid.UUID,
    document_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_dss_viewer),
    db_session: AsyncSession = Depends(get_db_session),
) -> DssDocumentResponse:
    """One document (the page polls this while it is generating)."""
    project = await _accessible_project(project_id, current_user, db_session)
    return await _dss_response(await _dss_document(project, document_id, db_session), project, current_user, db_session)


@router.post("/projects/{project_id}/memoranda", response_model=DssDocumentResponse, status_code=202)
async def create_dss_document(
    project_id: uuid.UUID,
    payload: CreateDssDocumentRequest,
    background_tasks: BackgroundTasks,
    current_user: CurrentUser = Depends(require_dss_editor),
    db_session: AsyncSession = Depends(get_db_session),
    generation: DssGeneration = Depends(get_dss_generation),
) -> DssDocumentResponse:
    """Start generating a document in the background and answer at once ("generating"). A Daily
    Memo needs its type and a verified logbook's date; the type's data (or the manager's notes)
    is checked here, before any AI call."""
    project = await _accessible_project(project_id, current_user, db_session)
    notes = None
    if payload.kind == DAILY_MEMORANDUM:
        if payload.memo_type is None:
            raise HTTPException(status_code=422, detail="Choose the type of the Daily Memo.")
        if payload.memo_date is None:
            raise HTTPException(status_code=422, detail="Choose the date of a verified Daily Logbook.")
        notes = clean_notes(payload.memo_type, payload.notes)
        if payload.memo_type in PROGRESS_TYPES:
            found = await DailyLogbookRepository(db_session).get_by_date(project.id, payload.memo_date)
            if found is None or found[0].status != "verified":
                raise HTTPException(status_code=422, detail=NO_LOGBOOK)
        else:
            # The facts of the other types come from the project records (the retriever), checked here too.
            user = await UserRepository(db_session).get_by_username(current_user.username)
            retriever = ProjectRecordRetriever(
                store=generation.store, embedding_service=generation.embedding_service, rerank_service=generation.rerank_service,
                scope=await scope_for_account(user, db_session) if user is not None else RecordScope.nothing(),
            )
            problem = memo_problem(payload.memo_type, await retriever.for_memo(payload.memo_type, project.id, payload.memo_date), notes)
            if problem:
                raise HTTPException(status_code=422, detail=problem)
    else:
        progress, _, _ = await load_project_progress(project, db_session, local_time.today())
        if progress is None:
            raise HTTPException(status_code=422, detail="The PERT-CPM schedule has not been imported, so there is no progress to catch up on.")
        if not behind_rows(progress):
            raise HTTPException(status_code=422, detail="No activity is behind schedule, so no Catch-up Plan is needed.")
    recipient = await _contractor_member(project, payload.recipient_id, db_session) if payload.recipient_id else await _default_recipient(project, db_session)
    now = datetime.now(timezone.utc)
    document = await DssDocumentRepository(db_session).add(
        DssDocument(
            id=uuid.uuid4(), project_id=project.id, kind=payload.kind, status="generating",
            memo_type=payload.memo_type if payload.kind == DAILY_MEMORANDUM else None, notes=notes,
            memo_date=payload.memo_date if payload.kind == DAILY_MEMORANDUM else None,
            recipient_id=recipient.id if recipient else None, recipient_username=recipient.username if recipient else None,
            started_at=now, created_by=current_user.username, created_at=now, updated_by=current_user.username, updated_at=now,
        )
    )
    background_tasks.add_task(run_dss_generation, document.id, now, current_user.username, generation)
    return await _dss_response(document, project, current_user, db_session)


@router.post("/projects/{project_id}/memoranda/{document_id}/regenerate", response_model=DssDocumentResponse, status_code=202)
async def regenerate_dss_document(
    project_id: uuid.UUID,
    document_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    current_user: CurrentUser = Depends(require_dss_editor),
    db_session: AsyncSession = Depends(get_db_session),
    generation: DssGeneration = Depends(get_dss_generation),
) -> DssDocumentResponse:
    """"Try again" for a letter that could not be created: the same type, date, notes and
    recipient. A draft is edited or discarded instead; a sent letter is history."""
    project = await _accessible_project(project_id, current_user, db_session)
    document = await _dss_document(project, document_id, db_session)
    if document.status == "sent":
        raise HTTPException(status_code=409, detail="A sent document cannot be generated again.")
    if _dss_state(document)[0] == "draft":
        raise HTTPException(status_code=409, detail="A draft is edited or discarded, not generated again.")
    now = datetime.now(timezone.utc)
    started_at = await DssDocumentRepository(db_session).claim_generation(
        document, username=current_user.username, now=now, stale_before=now - GENERATION_STALE_AFTER
    )
    if started_at is None:
        raise HTTPException(status_code=409, detail="The document is being generated. Wait for it to finish.")
    background_tasks.add_task(run_dss_generation, document.id, started_at, current_user.username, generation)
    return await _dss_response(document, project, current_user, db_session)


@router.patch("/projects/{project_id}/memoranda/{document_id}", response_model=DssDocumentResponse)
async def update_dss_document(
    project_id: uuid.UUID,
    document_id: uuid.UUID,
    payload: UpdateDssDocumentRequest,
    current_user: CurrentUser = Depends(require_dss_editor),
    db_session: AsyncSession = Depends(get_db_session),
) -> DssDocumentResponse:
    """The manager's edits of a draft: subject, text and recipient (a sent document is read-only)."""
    project = await _accessible_project(project_id, current_user, db_session)
    document = await _dss_document(project, document_id, db_session)
    if _dss_state(document)[0] != "draft":
        raise HTTPException(status_code=409, detail="Only a draft can be edited.")
    if "recipient_id" in payload.model_fields_set:
        recipient = await _contractor_member(project, payload.recipient_id, db_session) if payload.recipient_id else None
        document.recipient_id = recipient.id if recipient else None
        document.recipient_username = recipient.username if recipient else None
    if payload.subject is not None:
        document.subject = payload.subject
    if payload.body is not None:
        document.body = payload.body
    document.updated_by = current_user.username
    await DssDocumentRepository(db_session).save(document)
    return await _dss_response(document, project, current_user, db_session)


@router.delete("/projects/{project_id}/memoranda/{document_id}")
async def discard_dss_document(
    project_id: uuid.UUID,
    document_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_dss_editor),
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    """Delete a draft, failed or sent document (managers only). A sent one goes with its letter and
    the contractor's notification, in one commit: it is gone everywhere."""
    project = await _accessible_project(project_id, current_user, db_session)
    document = await _dss_document(project, document_id, db_session)
    if _dss_state(document)[0] == "generating":
        raise HTTPException(status_code=409, detail="The document is being generated. Wait for it to finish.")
    kind, status = document.kind, document.status
    await DssDocumentRepository(db_session).delete(document)
    await audit.record(
        db_session, audit.MEMORANDUM_DELETED, current_user, target_type="memorandum", target_id=document_id,
        details={"project_code": project.project_code, "kind": kind, "status": status},
    )
    return {"deleted": str(document_id)}


@router.post("/projects/{project_id}/memoranda/{document_id}/send", response_model=DssDocumentResponse)
async def send_dss_document(
    project_id: uuid.UUID,
    document_id: uuid.UUID,
    payload: SendDssDocumentRequest,
    current_user: CurrentUser = Depends(require_dss_editor),
    db_session: AsyncSession = Depends(get_db_session),
) -> DssDocumentResponse:
    """Send the draft to a contractor member as a project letter (it notifies only them)."""
    project = await _accessible_project(project_id, current_user, db_session)
    document = await _dss_document(project, document_id, db_session)
    if _dss_state(document)[0] != "draft" or not document.body or not document.subject:
        raise HTTPException(status_code=409, detail="Only a draft can be sent.")
    recipient_id = payload.recipient_id or document.recipient_id
    if recipient_id is None:
        raise HTTPException(status_code=422, detail="Choose the contractor to send it to.")
    recipient = await _contractor_member(project, recipient_id, db_session)
    document.recipient_id, document.recipient_username = recipient.id, recipient.username
    document.sent_by, document.sent_at = current_user.username, datetime.now(timezone.utc)  # the header's date: the sending date
    header_text = await _memorandum_header(document, project, db_session)
    letter_body = letter_text(header_text, without_citations(document.body), _memorandum_closing())  # never a fact ID, also after edits
    if len(letter_body) > LETTER_BODY_MAX:
        raise HTTPException(status_code=422, detail=f"The memorandum is longer than {LETTER_BODY_MAX:,} characters. Shorten it before sending.")
    await DssDocumentRepository(db_session).send(
        document,
        ProjectLetter(
            id=uuid.uuid4(), project_id=project.id, sender_username=current_user.username, recipient_id=recipient.id,
            recipient_username=recipient.username, category=document.kind, subject=document.subject, body=letter_body,
        ),
        username=current_user.username,
    )
    await audit.record(
        db_session, audit.MEMORANDUM_SENT, current_user, target_type="memorandum", target_id=document.id,
        details={"project_code": project.project_code, "kind": document.kind, "recipient": recipient.username},
    )
    return await _dss_response(document, project, current_user, db_session)


# --- SWA uploaded as Excel (managers) -------------------------------------------------------------
# The manager uploads the project's Statement of Work Accomplished (Excel): POST .../swa/preview
# reads it as encoded and checks it against the PERT-CPM and the verified site logs (nothing is
# saved); POST .../swa saves the previewed file (read again; an error such as an SWA of another
# project, or one without a printed total accomplishment to date, is refused). The SWA is the ONLY
# actual: progress takes the latest SWA on or before a date as encoded (services/progress.py), held
# until the next one; planned stays the PERT-CPM's. Saving or deleting an SWA re-checks the
# progress status (with the contractors' notices).
# The office keeps one SWA workbook and updates it every month: each month's upload is a new SWA;
# a workbook with a sheet per month is read on the chosen (else the latest) month's sheet, and an
# SWA saved again for the same reporting date replaces the earlier one (a corrected file).

require_swa_uploader = require_roles(*SWA_UPLOAD_ROLES)
SWA_NOT_FOUND = "SWA not found."


async def _read_swa(
    project: Project, file: UploadFile, as_of_text: str | None, db_session: AsyncSession, sheet: str | None = None,
) -> tuple[str, str, dict, list[tuple[str, str]], bytes]:
    """(file name, SHA-256, content, the workbook's SWA sheets, the file's bytes) of an uploaded SWA, read and
    checked; as_of_text: the date the manager confirmed (else the reporting period's last day read
    from the sheet); sheet: the workbook's sheet the manager picked (else the month's or latest)."""
    filename, extension, content = await _read_valid_upload(file)
    if extension != "xlsx":
        raise HTTPException(status_code=422, detail="Upload the SWA as an Excel file (.xlsx).")
    try:
        read = await asyncio.to_thread(read_swa_excel, content, sheet, (as_of_text or "").strip() or None)
    except SwaExcelError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    text = (as_of_text or "").strip() or read.detected.get("as_of")
    if not text:
        raise HTTPException(status_code=422, detail="Enter the SWA's reporting date (the last day of its period): it could not be read from the sheet.")
    try:
        as_of = date.fromisoformat(text)
    except ValueError:
        raise HTTPException(status_code=422, detail="Enter the SWA's reporting date as YYYY-MM-DD.") from None
    if as_of > local_time.today():
        raise HTTPException(status_code=422, detail="The SWA's reporting date cannot be after today.")
    if as_of < project.start_date:
        raise HTTPException(status_code=422, detail="The SWA's reporting date is before the project's start date.")
    progress, _, _ = await load_project_progress(project, db_session, as_of)
    previous = await SwaUploadRepository(db_session).latest_on_or_before(project.id, as_of - timedelta(days=1))
    built = build_swa_content(read, as_of, await boq_items(project, db_session), progress, previous.content if previous else None)
    return filename, hashlib.sha256(content).hexdigest(), built, read.sheets, content


def _round_or_none(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def _swa_item(row: dict) -> dict:
    """An SWA item as read (blank cells stay None)."""
    return {
        "item_no": row["item_no"], "description": row["description"], "unit": row["unit"], "quantity": row["quantity"],
        "to_date": row["qty"]["to_date"], "percent_done": _round_or_none(row["percent_done"], 2), "weight": _round_or_none(row["weight"], 4),
    }


def _swa_summary(upload: SwaUpload) -> dict:
    computed = upload.content["computed"]
    return {
        "id": str(upload.id), "as_of": upload.as_of.isoformat(), "filename": upload.filename, "actual_percent": upload.actual_percent,
        "this_period_percent": computed.get("this_period_percent"), "items": computed["items"], "actual_from": computed["actual_from"],
        "checks": upload.content["checks"], "uploaded_by": upload.uploaded_by, "uploaded_at": upload.uploaded_at.isoformat(),
        "has_file": upload.storage_key is not None,
    }


SWA_STORAGE = "swa_upload"


async def _delete_swa_file(storage: DocumentStorage, upload_storage_key: str | None) -> None:
    """The SWA's stored Excel goes with it (a file already missing is fine)."""
    if upload_storage_key:
        try:
            await storage.delete(upload_storage_key)
        except Exception as error:
            logger.warning("The stored SWA file %s could not be deleted: %s", upload_storage_key, error)


@router.get("/projects/{project_id}/swa")
async def list_swa_uploads(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_swa_uploader),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[dict]:
    project = await _accessible_project(project_id, current_user, db_session)
    return [_swa_summary(upload) for upload in await SwaUploadRepository(db_session).list_for_project(project.id)]


@router.post("/projects/{project_id}/swa/preview")
async def preview_swa_upload(
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    as_of: str | None = Form(None),
    sheet: str | None = Form(None),
    current_user: CurrentUser = Depends(require_swa_uploader),
    db_session: AsyncSession = Depends(get_db_session),
) -> dict:
    """Read and check the SWA for the manager (nothing is saved)."""
    project = await _accessible_project(project_id, current_user, db_session)
    filename, file_hash, content, sheets, _ = await _read_swa(project, file, as_of, db_session, sheet)
    as_of_date = date.fromisoformat(content["as_of"])
    planned, _, _ = await load_project_progress(project, db_session, as_of_date)
    replaces = await SwaUploadRepository(db_session).for_date(project.id, as_of_date)
    items = [row for row in content["rows"] if row["kind"] == "item"]
    return {
        "filename": filename, "file_hash": file_hash, "as_of": content["as_of"], "detected": content["detected"], "sheet": content["sheet"],
        "sheets": [{"name": name, "as_of": ending or None} for name, ending in sheets],
        "replaces": [_swa_summary(upload) for upload in replaces],
        "computed": content["computed"], "checks": content["checks"], "can_save": not swa_has_errors(content),
        "planned_percent": planned.planned_percent if planned else None,
        "items": [
            _swa_item(row)
            for row in items
        ],
    }


@router.post("/projects/{project_id}/swa", status_code=201)
async def save_swa_upload(
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    file_hash: str = Form(...),
    as_of: str | None = Form(None),
    sheet: str | None = Form(None),
    current_user: CurrentUser = Depends(require_swa_uploader),
    db_session: AsyncSession = Depends(get_db_session),
    index: ProjectIndexSync = Depends(get_project_index_sync),
    document_storage: DocumentStorage = Depends(get_document_storage),
) -> dict:
    """Save the previewed SWA (the same file and sheet, read again). Progress takes it from now on;
    an earlier SWA of the same reporting date is replaced."""
    project = await _accessible_project(project_id, current_user, db_session)
    filename, read_hash, content, _, file_bytes = await _read_swa(project, file, as_of, db_session, sheet)
    if read_hash != file_hash.strip().lower():
        raise HTTPException(status_code=409, detail="The file is not the one that was previewed. Preview it again before saving.")
    if swa_has_errors(content):
        raise HTTPException(status_code=422, detail=next(check["message"] for check in content["checks"] if check["level"] == "error"))
    repository = SwaUploadRepository(db_session)
    replaced = await repository.for_date(project.id, date.fromisoformat(content["as_of"]))
    replaced_files = [old.filename for old in replaced]  # read now: committing the new one expires them
    replaced_keys = [old.storage_key for old in replaced]
    # The Excel file is kept (downloaded again from the list); never a stored file without its row.
    upload_id = uuid.uuid4()
    storage_key = f"{SWA_STORAGE}/{upload_id}.xlsx"
    await document_storage.save(storage_key, file_bytes)
    try:
        upload = await repository.add(
            SwaUpload(
                id=upload_id, project_id=project.id, as_of=date.fromisoformat(content["as_of"]), filename=filename, file_hash=read_hash,
                storage_key=storage_key, content=content, actual_percent=content["computed"]["actual_percent"],
                uploaded_by=current_user.username, uploaded_at=datetime.now(timezone.utc),
            )
        )
    except Exception:
        await _delete_swa_file(document_storage, storage_key)
        raise
    await audit.record(
        db_session, audit.SWA_UPLOADED, current_user, target_type="project", target_id=project.id,
        details={"project_code": project.project_code, "as_of": upload.as_of.isoformat(), "actual_percent": upload.actual_percent, "filename": filename,
                 "sheet": content["sheet"], "replaced": replaced_files},
    )
    for old in replaced:
        await repository.delete(old)
    for key in replaced_keys:
        await _delete_swa_file(document_storage, key)
    await update_progress_status(project.id, db_session)
    index.changed(project.id)
    return _swa_summary(upload)


@router.get("/projects/{project_id}/swa/{upload_id}")
async def get_swa_upload(
    project_id: uuid.UUID,
    upload_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_swa_uploader),
    db_session: AsyncSession = Depends(get_db_session),
) -> dict:
    """A saved SWA opened from the list: its figures, checks and the items as read (the file itself is not kept)."""
    project = await _accessible_project(project_id, current_user, db_session)
    upload = await SwaUploadRepository(db_session).get(project.id, upload_id)
    if upload is None:
        raise HTTPException(status_code=404, detail=SWA_NOT_FOUND)
    planned, _, _ = await load_project_progress(project, db_session, upload.as_of)
    content = upload.content
    return {
        **_swa_summary(upload), "sheet": content.get("sheet", ""), "detected": content.get("detected", {}), "computed": content["computed"],
        "planned_percent": planned.planned_percent if planned else None,
        "items": [
            _swa_item(row)
            for row in content["rows"] if row["kind"] == "item"
        ],
    }


@router.get("/projects/{project_id}/swa/{upload_id}/file")
async def download_swa_file(
    project_id: uuid.UUID,
    upload_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_swa_uploader),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
) -> Response:
    """The SWA's original Excel file, byte for byte (downloaded)."""
    project = await _accessible_project(project_id, current_user, db_session)
    upload = await SwaUploadRepository(db_session).get(project.id, upload_id)
    if upload is None:
        raise HTTPException(status_code=404, detail=SWA_NOT_FOUND)
    if not upload.storage_key:
        raise HTTPException(status_code=404, detail="This SWA was uploaded before the files were kept: upload it again to keep its Excel file.")
    content = await document_storage.load(upload.storage_key)
    if content is None:
        logger.error("Stored SWA file is missing for upload %s", upload.id)
        raise HTTPException(status_code=404, detail="The SWA's Excel file could not be found.")
    return _stored_file_response(content, upload.storage_key, upload.filename, inline=False)


@router.delete("/projects/{project_id}/swa/{upload_id}")
async def delete_swa_upload(
    project_id: uuid.UUID,
    upload_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_swa_uploader),
    db_session: AsyncSession = Depends(get_db_session),
    index: ProjectIndexSync = Depends(get_project_index_sync),
    document_storage: DocumentStorage = Depends(get_document_storage),
) -> dict[str, str]:
    """Delete an uploaded SWA (and its stored Excel): the actual goes back to the earlier SWA (none: no actual progress)."""
    project = await _accessible_project(project_id, current_user, db_session)
    repository = SwaUploadRepository(db_session)
    upload = await repository.get(project.id, upload_id)
    if upload is None:
        raise HTTPException(status_code=404, detail=SWA_NOT_FOUND)
    as_of = upload.as_of.isoformat()
    storage_key = upload.storage_key
    await repository.delete(upload)
    await _delete_swa_file(document_storage, storage_key)
    await audit.record(db_session, audit.SWA_DELETED, current_user, target_type="project", target_id=project.id, details={"project_code": project.project_code, "as_of": as_of})
    await update_progress_status(project.id, db_session)
    index.changed(project.id)
    return {"deleted": str(upload_id)}


# --- Weekly Accomplishment Report (SD-ECO-ECO-009, Stage 6) ---------------------------------
# Built by code (services/weekly_reports.py), no AI: the week's verified logbook data comes from
# the project records through the retriever's exact filters (for_weekly_report), the project
# details from the project and the Project Cost from boq_items(). Only a manager generates; each
# generation is saved (the history of the week). The manager and the project's site engineer and
# contractor members view and print the saved reports; admins are refused.

require_weekly_report_viewer = require_roles(*WEEKLY_REPORT_VIEWER_ROLES)
require_weekly_report_editor = require_roles(*WEEKLY_REPORT_EDITOR_ROLES)
REPORT_NOT_FOUND = "Report not found."


def _weekly_summary(report: WeeklyReport) -> dict:
    return {
        "id": str(report.id), "project_id": str(report.project_id), "week_start": report.week_start, "week_end": report.week_end,
        "war_no": report.war_no, "created_by": report.created_by, "created_at": report.created_at,
    }


async def _report_records(project: Project, current_user: CurrentUser, store: ProjectRecordStore, fetch) -> list:
    """The records of a report, read with the manager's scope (every project, every record type)
    and exact filters only, so the embedding and rerank services are never called."""
    retriever = ProjectRecordRetriever(store=store, embedding_service=None, rerank_service=None, scope=RecordScope.for_user(current_user.role, []))
    try:
        return await fetch(retriever)
    except Exception as error:
        logger.warning("Report records of %s could not be read: %s", project.project_code, error)
        raise HTTPException(status_code=503, detail="The project records could not be read right now. Try again later.") from None


async def _check_records(project: Project, logbooks: list[DailyLogbook], documents: list, db_session: AsyncSession) -> None:
    """409 when the indexed records of the period differ from the database (records_problem)."""
    logbook_ids = {str(logbook.id) for logbook in logbooks}
    link_ids = {
        str(link.id) for link in await LogbookLineLinkRepository(db_session).list_activity_links(project.id)
        if str(link.logbook_id) in logbook_ids and link.activity_code
    }
    concern_ids = {
        str(logbook.id) for logbook in logbooks
        if concern_rows((logbook.reviewed_data if logbook.reviewed_data is not None else logbook.extracted_data) or {})
    }
    problem = records_problem(documents, logbook_ids=logbook_ids, concern_logbook_ids=concern_ids, link_ids=link_ids)
    if problem:
        raise HTTPException(status_code=409, detail=problem)


async def _report_project(project: Project, db_session: AsyncSession) -> ReportProject:
    """PROJECT DETAILS of the reports, as they are now (Project Cost from boq_items())."""
    return ReportProject(
        code=project.project_code, title=project.name, location=project.location, start_date=project.start_date,
        completion_date=project.end_date, status=project.status, project_cost=project_cost(await boq_items(project, db_session)),
        cost_source=BOQ_SOURCE, contractor=await _project_contractor(project, db_session),
    )


async def _project_contractor(project: Project, db_session: AsyncSession) -> str:
    """The full name of the project's contractor: the active contractor member added first
    (blank when there is none or the account has no name)."""
    members = [
        (member.assigned_at, user) for member, user in await ProjectRepository(db_session).list_members(project.id)
        if user.role == CONTRACTOR and user.is_active
    ]
    members.sort(key=lambda pair: pair[0])
    return (members[0][1].name or "").strip() if members else ""


@router.get("/projects/{project_id}/weekly-reports/weeks", response_model=list[WeeklyReportWeekResponse])
async def list_weekly_report_weeks(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_weekly_report_editor),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[WeeklyReportWeekResponse]:
    """The Monday-Sunday weeks with verified logbooks (latest first), for the manager to choose."""
    project = await _accessible_project(project_id, current_user, db_session)
    weeks = report_weeks(project.start_date, await DailyLogbookRepository(db_session).verified_dates(project.id))
    return [
        WeeklyReportWeekResponse(week_start=monday, week_end=monday + timedelta(days=6), war_no=war_no(project.start_date, monday), logbook_days=days)
        for monday, days in weeks
    ]


@router.get("/projects/{project_id}/weekly-reports", response_model=list[WeeklyReportSummaryResponse])
async def list_weekly_reports(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_weekly_report_viewer),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[WeeklyReportSummaryResponse]:
    project = await _accessible_project(project_id, current_user, db_session)
    return [WeeklyReportSummaryResponse(**_weekly_summary(report)) for report in await WeeklyReportRepository(db_session).list_for_project(project.id)]


@router.get("/projects/{project_id}/weekly-reports/{report_id}", response_model=WeeklyReportResponse)
async def get_weekly_report(
    project_id: uuid.UUID,
    report_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_weekly_report_viewer),
    db_session: AsyncSession = Depends(get_db_session),
) -> WeeklyReportResponse:
    project = await _accessible_project(project_id, current_user, db_session)
    report = await WeeklyReportRepository(db_session).get(project.id, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=REPORT_NOT_FOUND)
    return WeeklyReportResponse(**_weekly_summary(report), content=report.content)


@router.delete("/projects/{project_id}/weekly-reports/{report_id}")
async def delete_weekly_report(
    project_id: uuid.UUID,
    report_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_weekly_report_editor),
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    """Delete one saved report (any generation; managers only)."""
    project = await _accessible_project(project_id, current_user, db_session)
    reports = WeeklyReportRepository(db_session)
    report = await reports.get(project.id, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=REPORT_NOT_FOUND)
    war = report.war_no
    await reports.delete(report)
    await audit.record(
        db_session, audit.WEEKLY_REPORT_DELETED, current_user, target_type="weekly_report", target_id=report_id,
        details={"project_code": project.project_code, "war_no": war},
    )
    return {"deleted": str(report_id)}


@router.post("/projects/{project_id}/weekly-reports", response_model=WeeklyReportResponse, status_code=201)
async def create_weekly_report(
    project_id: uuid.UUID,
    payload: CreateWeeklyReportRequest,
    current_user: CurrentUser = Depends(require_weekly_report_editor),
    db_session: AsyncSession = Depends(get_db_session),
    store: ProjectRecordStore = Depends(get_project_record_store),
) -> WeeklyReportResponse:
    """Build the week's report from the verified data and save it (a new row every time)."""
    project = await _accessible_project(project_id, current_user, db_session)
    monday = payload.week_start
    if monday.weekday() != 0:
        raise HTTPException(status_code=422, detail=NOT_A_MONDAY)
    if war_no(project.start_date, monday) < 1:
        raise HTTPException(status_code=422, detail=BEFORE_START)
    sunday = monday + timedelta(days=6)
    logbooks = await DailyLogbookRepository(db_session).verified_between(project.id, monday, sunday)
    if not logbooks:
        raise HTTPException(status_code=422, detail=NO_VERIFIED_LOGBOOK)
    documents = await _report_records(project, current_user, store, lambda retriever: retriever.for_weekly_report(project.id, monday))
    await _check_records(project, logbooks, documents, db_session)
    activities = await ProjectActivityRepository(db_session).list_for_project(project.id)
    content = build_weekly_report(
        await _report_project(project, db_session), monday, documents, activities={activity.code: (activity.description, activity.sort_order) for activity in activities}
    )
    report = await WeeklyReportRepository(db_session).add(
        WeeklyReport(
            id=uuid.uuid4(), project_id=project.id, week_start=monday, week_end=sunday, war_no=content["war_no"], content=content,
            created_by=current_user.username, created_at=datetime.now(timezone.utc),
        )
    )
    await audit.record(
        db_session, audit.WEEKLY_REPORT_GENERATED, current_user, target_type="weekly_report", target_id=report.id,
        details={"project_code": project.project_code, "war_no": report.war_no, "week_start": monday.isoformat()},
    )
    return WeeklyReportResponse(**_weekly_summary(report), content=report.content)


# --- Monthly Progress Report and contract changes (Stage 6) ---------------------------------
# Built by code (services/monthly_reports.py), no AI, with the same rules as the weekly report:
# the month's logbook data through the retriever's exact filters (for_monthly_report), the
# progress from the progress code, the BOQ from boq_items() and the latest contract change. Only
# a manager generates and enters the contract values (on a saved report's statement); the manager
# and the project's site engineer and contractor members view and print the saved reports; admins
# are refused.

require_monthly_report_viewer = require_roles(*MONTHLY_REPORT_VIEWER_ROLES)
require_monthly_report_editor = require_roles(*MONTHLY_REPORT_EDITOR_ROLES)
require_contract_change_editor = require_roles(*CONTRACT_CHANGE_ROLES)


def _monthly_summary(report: MonthlyReport) -> dict:
    return {
        "id": str(report.id), "project_id": str(report.project_id), "month_start": report.month_start, "as_of": report.as_of,
        "mpr_no": report.mpr_no, "created_by": report.created_by, "created_at": report.created_at,
    }


def _contract_values(change: ContractChange) -> ContractValues:
    return ContractValues(
        revised_contract_amount=change.revised_contract_amount, suspension_days=change.suspension_days, extension_days=change.extension_days,
    )


def _contract_change_ref(change: ContractChange) -> dict:
    """Which contract change a report's statement uses (saved in the report)."""
    return {"id": str(change.id), "created_by": change.created_by, "created_at": change.created_at.isoformat()}


@router.get("/projects/{project_id}/monthly-reports/months", response_model=list[MonthlyReportMonthResponse])
async def list_monthly_report_months(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_monthly_report_editor),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[MonthlyReportMonthResponse]:
    """The calendar months with verified logbooks (latest first), for the manager to choose."""
    project = await _accessible_project(project_id, current_user, db_session)
    today = local_time.today()
    months = report_months(project.start_date, await DailyLogbookRepository(db_session).verified_dates(project.id))
    return [
        MonthlyReportMonthResponse(month_start=first, as_of=as_of_date(first, today), mpr_no=mpr_no(project.start_date, first), logbook_days=days)
        for first, days in months if first <= today
    ]


@router.get("/projects/{project_id}/monthly-reports", response_model=list[MonthlyReportSummaryResponse])
async def list_monthly_reports(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_monthly_report_viewer),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[MonthlyReportSummaryResponse]:
    project = await _accessible_project(project_id, current_user, db_session)
    return [MonthlyReportSummaryResponse(**_monthly_summary(report)) for report in await MonthlyReportRepository(db_session).list_for_project(project.id)]


@router.get("/projects/{project_id}/monthly-reports/{report_id}", response_model=MonthlyReportResponse)
async def get_monthly_report(
    project_id: uuid.UUID,
    report_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_monthly_report_viewer),
    db_session: AsyncSession = Depends(get_db_session),
) -> MonthlyReportResponse:
    project = await _accessible_project(project_id, current_user, db_session)
    report = await MonthlyReportRepository(db_session).get(project.id, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=REPORT_NOT_FOUND)
    return MonthlyReportResponse(**_monthly_summary(report), content=report.content)


@router.delete("/projects/{project_id}/monthly-reports/{report_id}")
async def delete_monthly_report(
    project_id: uuid.UUID,
    report_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_monthly_report_editor),
    db_session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    """Delete one saved report (any generation; managers only). The contract changes stay."""
    project = await _accessible_project(project_id, current_user, db_session)
    reports = MonthlyReportRepository(db_session)
    report = await reports.get(project.id, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=REPORT_NOT_FOUND)
    mpr = report.mpr_no
    await reports.delete(report)
    await audit.record(
        db_session, audit.MONTHLY_REPORT_DELETED, current_user, target_type="monthly_report", target_id=report_id,
        details={"project_code": project.project_code, "mpr_no": mpr},
    )
    return {"deleted": str(report_id)}


@router.post("/projects/{project_id}/monthly-reports", response_model=MonthlyReportResponse, status_code=201)
async def create_monthly_report(
    project_id: uuid.UUID,
    payload: CreateMonthlyReportRequest,
    current_user: CurrentUser = Depends(require_monthly_report_editor),
    db_session: AsyncSession = Depends(get_db_session),
    store: ProjectRecordStore = Depends(get_project_record_store),
) -> MonthlyReportResponse:
    """Build the month's report (as of its last day, or today) and save it (a new row every time)."""
    project = await _accessible_project(project_id, current_user, db_session)
    first, today = payload.month_start, local_time.today()
    if first.day != 1:
        raise HTTPException(status_code=422, detail=NOT_FIRST_OF_MONTH)
    if first > today:
        raise HTTPException(status_code=422, detail=FUTURE_MONTH)
    if mpr_no(project.start_date, first) < 1:
        raise HTTPException(status_code=422, detail=BEFORE_START_MONTH)
    as_of = as_of_date(first, today)
    logbooks = await DailyLogbookRepository(db_session).verified_between(project.id, first, as_of)
    if not logbooks:
        raise HTTPException(status_code=422, detail=NO_VERIFIED_LOGBOOK_MONTH)
    progress, _, _ = await load_project_progress(project, db_session, as_of)
    if progress is None:
        raise HTTPException(status_code=422, detail=NO_SCHEDULE)
    # The month's SWA: the latest upload dated in the month (the newest file of that date).
    upload = next((item for item in await SwaUploadRepository(db_session).list_for_project(project.id) if first <= item.as_of <= as_of), None)
    if upload is None:
        raise HTTPException(status_code=422, detail=NO_SWA_FOR_MONTH)
    month_swa = MonthSwa(upload.as_of, upload.filename, upload.actual_percent, upload.content)
    documents = await _report_records(project, current_user, store, lambda retriever: retriever.for_monthly_report(project.id, first, as_of))
    await _check_records(project, logbooks, documents, db_session)
    latest = await ContractChangeRepository(db_session).latest(project.id)
    content = build_monthly_report(
        await _report_project(project, db_session), first, as_of, documents, progress, month_swa,
        _contract_values(latest) if latest else ContractValues(), contract_change=_contract_change_ref(latest) if latest else None,
    )
    report = await MonthlyReportRepository(db_session).add(
        MonthlyReport(
            id=uuid.uuid4(), project_id=project.id, month_start=first, as_of=as_of, mpr_no=content["mpr_no"], content=content,
            created_by=current_user.username, created_at=datetime.now(timezone.utc),
        )
    )
    await audit.record(
        db_session, audit.MONTHLY_REPORT_GENERATED, current_user, target_type="monthly_report", target_id=report.id,
        details={"project_code": project.project_code, "mpr_no": report.mpr_no, "month_start": first.isoformat()},
    )
    return MonthlyReportResponse(**_monthly_summary(report), content=report.content)


@router.put("/projects/{project_id}/monthly-reports/{report_id}/contract", response_model=MonthlyReportResponse)
async def save_monthly_report_contract(
    project_id: uuid.UUID,
    report_id: uuid.UUID,
    payload: ContractChangeRequest,
    current_user: CurrentUser = Depends(require_contract_change_editor),
    db_session: AsyncSession = Depends(get_db_session),
) -> MonthlyReportResponse:
    """The contract values entered on the report's statement: saved as a new contract change (the
    earlier ones stay as history; later reports start from it) and the report's contract rows
    computed again and saved."""
    project = await _accessible_project(project_id, current_user, db_session)
    reports = MonthlyReportRepository(db_session)
    report = await reports.get(project.id, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=REPORT_NOT_FOUND)
    change = ContractChange(
        id=uuid.uuid4(), project_id=project.id, revised_contract_amount=payload.revised_contract_amount,
        suspension_days=payload.suspension_days, extension_days=payload.extension_days,
        created_by=current_user.username, created_at=datetime.now(timezone.utc),
    )
    content = revise_contract(report.content, _contract_values(change), _contract_change_ref(change))
    report = await reports.save_contract(report, change, content)
    await audit.record(
        db_session, audit.CONTRACT_VALUES_CHANGED, current_user, target_type="project", target_id=project.id,
        details={
            "project_code": project.project_code, "mpr_no": report.mpr_no,
            "revised_contract_amount": None if change.revised_contract_amount is None else str(change.revised_contract_amount),
            "suspension_days": change.suspension_days, "extension_days": change.extension_days,
        },
    )
    return MonthlyReportResponse(**_monthly_summary(report), content=report.content)


# --- General weather and location (main dashboard) ---------------------------------------
# A city or place the user chooses for general weather. It is never stored and never used
# as a construction site: project weather always uses the project's own coordinates.


@router.get("/weather", response_model=ProjectWeatherResponse)
async def get_general_weather(
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
    _: CurrentUser = Depends(require_workspace_user),
    weather_client: OpenMeteoClient = Depends(get_weather_client),
) -> ProjectWeatherResponse:
    try:
        cached = await weather_client.fetch(latitude, longitude)
    except WeatherUnavailableError as error:
        logger.warning("General weather unavailable: %s", error)
        raise HTTPException(status_code=503, detail="The weather forecast could not be loaded right now. Please try again later.") from None
    forecast = cached.forecast
    return ProjectWeatherResponse(
        status="ok", latitude=round(latitude, 4), longitude=round(longitude, 4), timezone=forecast.timezone,
        units=forecast.units, current=asdict(forecast.current) if forecast.current else None,
        daily=[asdict(day) for day in forecast.daily], **_weather_source(cached.provider),
    )


@router.get("/geocode", response_model=GeocodeResponse)
async def geocode_general_location(
    q: str,
    _: CurrentUser = Depends(require_workspace_user),
    geocoding_client: NominatimClient = Depends(get_geocoding_client),
) -> GeocodeResponse:
    query = " ".join(q.split())
    if not 3 <= len(query) <= 300:
        raise HTTPException(status_code=422, detail="Enter a place of 3 to 300 characters.")
    try:
        places = await geocoding_client.search(query)
    except GeocodingUnavailableError as error:
        logger.warning("General location search unavailable: %s", error)
        raise HTTPException(status_code=503, detail="The location search is unavailable right now. Please try again later.") from None
    return GeocodeResponse(
        query=query,
        results=[GeocodePlace(display_name=p.display_name, latitude=p.latitude, longitude=p.longitude) for p in places],
    )


# --- PERT-CPM activities -----------------------------------------------------------------
# A manager imports the schedule from the item table of the contractor's PERT-CPM Excel/CSV
# file on Schedule setup: POST .../activities/import previews it (nothing is saved, the stored
# file is unchanged) and PUT .../activities saves it, reading the same file again. Planned dates
# come from the file (CPM from its predecessors, its Start/Finish columns or its bar chart). Once
# imported, the manager may edit the schedule in the system (PUT .../activities/edit,
# services/schedule_edit.py); the planned dates are rebuilt the same way. The whole list is
# replaced in one transaction. Everyone who can open the project may view the activities.

require_activity_editor = require_roles(*PROJECT_ACTIVITY_EDITOR_ROLES)


async def _activities_response(project: Project, db_session: AsyncSession) -> ProjectActivitiesResponse:
    activities = await ProjectActivityRepository(db_session).list_for_project(project.id)
    baseline = await DocumentMetadataRepository(db_session).get_project_document(project.id, PERT_CPM)
    summary = summarize(project.start_date, project.end_date, activities) if activities else None
    return ProjectActivitiesResponse(
        project_id=str(project.id),
        source=activities[0].source if activities else None,
        has_pert_cpm_file=baseline is not None,
        entered_by=activities[0].entered_by if activities else None,
        saved_at=max(activity.created_at for activity in activities) if activities else None,
        activities=[
            ProjectActivityResponse(
                code=a.code, item_no=a.item_no, work_group=a.work_group, description=a.description,
                duration_days=a.duration_days, predecessors=list(a.predecessors), unit=a.unit, quantity=a.quantity,
                unit_cost=a.unit_cost, amount=a.amount, work_setting=a.work_setting, planned_start=a.planned_start,
                planned_finish=a.planned_finish, total_float=a.total_float, is_critical=a.is_critical,
            )
            for a in activities
        ],
        summary=ActivityScheduleSummaryResponse(**asdict(summary)) if summary else None,
    )


@router.get("/projects/{project_id}/activities", response_model=ProjectActivitiesResponse)
async def list_project_activities(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ProjectActivitiesResponse:
    project = await _accessible_project(project_id, current_user, db_session)
    return await _activities_response(project, db_session)


TYPED_ACTIVITIES_REFUSED = (
    "Activities can only be saved from an imported PERT-CPM Excel or CSV file. Import the file on Schedule setup, "
    "check the preview, then save it."
)


@router.put("/projects/{project_id}/activities", response_model=ProjectActivitiesResponse)
async def replace_project_activities(
    project_id: uuid.UUID,
    import_hash: str | None = Form(None),
    file: UploadFile | None = File(None),
    current_user: CurrentUser = Depends(require_activity_editor),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> ProjectActivitiesResponse:
    """Save the schedule imported from the PERT-CPM file (the baseline, or the chosen file sent
    again), replacing the whole list. The file is read again and must be the previewed one
    (import_hash); activities typed into a request are refused, so every saved activity comes
    from the parsed file."""
    project = await _accessible_project(project_id, current_user, db_session)
    if not import_hash:
        raise HTTPException(status_code=422, detail=TYPED_ACTIVITIES_REFUSED)
    _, filename, content = await _import_source(project, file, db_session, document_storage)
    if hashlib.sha256(content).hexdigest() != import_hash.strip().lower():
        raise HTTPException(
            status_code=409, detail="The file is not the one that was previewed. Import it again and check the preview before saving."
        )
    table, schedule = await _read_schedule(project, filename, content)

    user = await _signed_in_account(current_user, db_session)
    await _save_schedule(project, table, schedule, user.username, db_session)
    await audit.record(
        db_session, audit.PERT_CPM_REIMPORTED, current_user, target_type="project", target_id=project.id,
        details={"project_code": project.project_code, "filename": filename, "activities": len(schedule.activities)},
    )
    response = await _activities_response(project, db_session)
    # A changed plan changes the planned % and so the progress status.
    await update_progress_status(project.id, db_session)
    index.changed(project.id)
    return response


@router.put("/projects/{project_id}/activities/edit", response_model=ProjectActivitiesResponse)
async def edit_project_activities(
    project_id: uuid.UUID,
    payload: EditActivitiesRequest,
    current_user: CurrentUser = Depends(require_activity_editor),
    db_session: AsyncSession = Depends(get_db_session),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> ProjectActivitiesResponse:
    """Save the schedule the manager edited (managers only): the whole list, its planned dates
    rebuilt as on import (CPM again, or the typed dates), the source and the bar chart's period
    headers kept. Progress, the SWA and the reports follow the edited schedule."""
    project = await _accessible_project(project_id, current_user, db_session)
    repository = ProjectActivityRepository(db_session)
    saved = await repository.list_for_project(project.id)
    if not saved:
        raise HTTPException(status_code=409, detail=NO_SCHEDULE_YET)
    source = saved[0].source
    previous = {a.code: (a.planned_start, a.planned_finish, a.bar_segments) for a in saved}
    edited = [
        EditedActivity(
            code=a.code, item_no=a.item_no, work_group=a.work_group, description=a.description, unit=a.unit, quantity=a.quantity,
            unit_cost=a.unit_cost, amount=a.amount, duration_days=a.duration_days, predecessors=tuple(a.predecessors),
            work_setting=a.work_setting, planned_start=a.planned_start, planned_finish=a.planned_finish,
        )
        for a in payload.activities
    ]
    try:
        rebuilt = rebuild_schedule(edited, source, project.start_date, previous)
    except ScheduleEditError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    user = await _signed_in_account(current_user, db_session)
    periods = [
        ProjectSchedulePeriod(project_id=project.id, sort_order=p.sort_order, label=p.label, start_date=p.start_date, end_date=p.end_date)
        for p in await repository.list_periods(project.id)
    ]
    rows = [
        ProjectActivity(
            project_id=project.id, code=a.code, item_no=a.item_no, work_group=a.work_group, description=a.description,
            duration_days=a.duration_days, predecessors=a.predecessors, unit=a.unit, quantity=a.quantity, unit_cost=a.unit_cost,
            amount=a.amount, work_setting=a.work_setting, planned_start=a.planned_start, planned_finish=a.planned_finish,
            total_float=a.total_float, is_critical=a.is_critical, sort_order=position, bar_segments=a.bar_segments,
            source=source, entered_by=user.username,
        )
        for position, a in enumerate(rebuilt)
    ]
    await repository.replace(project.id, rows, periods)
    await audit.record(
        db_session, audit.PERT_CPM_EDITED, current_user, target_type="project", target_id=project.id,
        details={"project_code": project.project_code, "activities": len(rows)},
    )
    response = await _activities_response(project, db_session)
    # A changed plan changes the planned % and so the progress status.
    await update_progress_status(project.id, db_session)
    index.changed(project.id)
    return response


async def _save_schedule(project: Project, table: ImportedTable, schedule: ImportedSchedule, username: str, db_session: AsyncSession) -> None:
    """Replace the project's activities and the bar chart's period headers with an imported schedule."""
    rows = [
        ProjectActivity(
            project_id=project.id, code=item.code, item_no=item.item_no, work_group=item.work_group,
            description=item.description, duration_days=item.duration_days, predecessors=list(item.predecessors),
            unit=item.unit, quantity=item.quantity, unit_cost=item.unit_cost, amount=item.amount,
            work_setting=item.work_setting, planned_start=item.planned_start, planned_finish=item.planned_finish,
            total_float=item.total_float, is_critical=item.is_critical, sort_order=index,
            bar_segments=[[start.isoformat(), end.isoformat()] for start, end in item.bar_segments] if item.bar_segments else None,
            source=SOURCE_BY_BASIS[schedule.basis], entered_by=username,
        )
        for index, item in enumerate(schedule.activities)
    ]
    periods = [
        ProjectSchedulePeriod(project_id=project.id, sort_order=index, label=period.label, start_date=period.start, end_date=period.end)
        for index, period in enumerate(table.periods)
    ]
    await ProjectActivityRepository(db_session).replace(project.id, rows, periods)


async def _auto_import_schedule(
    project_id: uuid.UUID, project_start: date, filename: str, content: bytes, username: str, db_session: AsyncSession
) -> ScheduleAutoImportResponse:
    """Read and save the schedule of a PERT-CPM baseline just uploaded, with the same import as
    Schedule setup. Never fails the upload: a file that cannot be read (a PDF or image, no item
    table) or a failed save is reported, and Schedule setup imports it then."""
    try:
        table = await asyncio.to_thread(import_schedule_table, filename, content, project_start)
        schedule = await asyncio.to_thread(build_schedule, table, project_start)
    except ScheduleImportError as error:
        return ScheduleAutoImportResponse(saved=False, activities=0, problem=str(error))
    try:
        project = await db_session.get(Project, project_id)
        if project is None:
            raise LookupError("project not found")
        await _save_schedule(project, table, schedule, username, db_session)
    except Exception as error:
        await db_session.rollback()
        logger.error("Schedule of project %s could not be saved from its PERT-CPM baseline: %s", project_id, error)
        return ScheduleAutoImportResponse(saved=False, activities=0, problem="The schedule could not be saved. Import it on Schedule setup.")
    await update_progress_status(project_id, db_session)
    return ScheduleAutoImportResponse(saved=True, activities=len(schedule.activities), problem=None)


@router.post("/projects/{project_id}/activities/import", response_model=ScheduleImportResponse)
async def import_project_activities(
    project_id: uuid.UUID,
    file: UploadFile | None = File(None),
    current_user: CurrentUser = Depends(require_activity_editor),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
) -> ScheduleImportResponse:
    """Read the schedule from the project's PERT-CPM baseline (or a chosen .xlsx/.csv file) for the
    manager to review. A preview only: nothing is saved and the stored file is never changed; the
    manager saves it with PUT /activities and the returned import_hash."""
    project = await _accessible_project(project_id, current_user, db_session)
    source, filename, content = await _import_source(project, file, db_session, document_storage)
    table, schedule = await _read_schedule(project, filename, content)
    starts = [a.planned_start for a in schedule.activities]
    finish = max(a.planned_finish for a in schedule.activities)
    return ScheduleImportResponse(
        source=source, filename=filename, import_hash=hashlib.sha256(content).hexdigest(), sheet=table.sheet,
        header_row=table.header_row, columns=table.columns, basis=schedule.basis,
        activities=[ImportedActivityResponse(**asdict(activity)) for activity in schedule.activities],
        renamed_codes=schedule.renamed_codes, ambiguous_predecessors=schedule.ambiguous_predecessors,
        critical_path=schedule.critical_path, planned_start=min(starts), planned_finish=finish,
        project_end_date=project.end_date, days_beyond_end=max((finish - project.end_date).days, 0),
        skipped=[asdict(row) for row in table.skipped], warnings=schedule.warnings,
    )


async def _import_source(
    project: Project, file: UploadFile | None, db_session: AsyncSession, document_storage: DocumentStorage
) -> tuple[str, str, bytes]:
    """("baseline" | "upload", file name, content): a chosen file, else the stored baseline."""
    baseline = await DocumentMetadataRepository(db_session).get_project_document(project.id, PERT_CPM)
    if baseline is None:
        raise HTTPException(status_code=409, detail="Upload the original PERT-CPM file for this project before importing its schedule.")
    if file is not None:
        filename, _, content = await _read_valid_upload(file)
        return "upload", filename, content
    content = await document_storage.load(baseline.storage_key) if baseline.storage_key else None
    if content is None:
        logger.error("Stored PERT-CPM file is missing for document %s", baseline.file_id)
        raise HTTPException(status_code=404, detail="The PERT-CPM file could not be found.")
    if len(content) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=422, detail=f"The file is too large to import ({MAX_IMPORT_BYTES // (1024 * 1024)} MB at most).")
    return "baseline", baseline.filename, content


async def _read_schedule(project: Project, filename: str, content: bytes) -> tuple[ImportedTable, ImportedSchedule]:
    def read() -> tuple[ImportedTable, ImportedSchedule]:
        table = import_schedule_table(filename, content, project.start_date)
        return table, build_schedule(table, project.start_date)

    try:
        return await asyncio.to_thread(read)
    except ScheduleImportError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


# --- Project with its PERT-CPM ----------------------------------------------------------
# A manager creates a project together with its PERT-CPM: the basic project details are
# typed in the form (never read from the file) and the original file becomes the baseline,
# in one commit, with the creating manager as the project's first member (managers open every
# project anyway; the membership shows who belongs to it, and they add only the others). The
# schedule is then read from the file (_auto_import_schedule). The other members are assigned
# afterwards with the existing rules.

_PROJECT_FORM_FIELDS = ("project_code", "name", "location", "start_date", "end_date", "latitude", "longitude", "status")


def _validation_issues(error: ValidationError) -> list[dict]:
    issues = []
    for issue in error.errors(include_url=False):
        field = [str(part) for part in issue.get("loc", ())]
        message = str(issue.get("msg", "Invalid value.")).removeprefix("Value error, ")
        issues.append({"loc": ["body", *field], "msg": message, "type": issue.get("type", "value_error")})
    return issues


@router.post("/projects/pert-cpm", response_model=ProjectDetailResponse, status_code=201)
async def create_project_from_pert_cpm(
    file: UploadFile = File(...),
    project_code: str | None = Form(None),
    name: str | None = Form(None),
    location: str | None = Form(None),
    start_date: str | None = Form(None),
    end_date: str | None = Form(None),
    latitude: str | None = Form(None),
    longitude: str | None = Form(None),
    status: str | None = Form(None),
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> ProjectDetailResponse:
    if current_user.role not in PROJECT_DOCUMENT_UPLOADERS[PERT_CPM]:
        raise HTTPException(status_code=403, detail="You do not have permission to do that.")

    # The same project rules as POST /projects (required fields, ranges, end >= start).
    values = dict(zip(_PROJECT_FORM_FIELDS, (project_code, name, location, start_date, end_date, latitude, longitude, status)))
    try:
        details = CreateProjectRequest.model_validate({key: value for key, value in values.items() if value not in (None, "")})
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=_validation_issues(error)) from None
    _check_location_editor(current_user, details.latitude, details.longitude)

    projects = ProjectRepository(db_session)
    if await projects.get_project_by_code(details.project_code) is not None:
        raise HTTPException(status_code=409, detail=DUPLICATE_PROJECT_CODE)
    creator = await _signed_in_account(current_user, db_session)

    filename, file_ext, content = await _read_valid_upload(file)

    file_id = uuid.uuid4()
    storage_key = f"{PERT_CPM}/{file_id}.{file_ext}"
    await document_storage.save(storage_key, content)
    document = DocumentMetadata(
        file_id=file_id,
        filename=filename,
        user_id=current_user.username,
        document_type=PERT_CPM,
        storage_key=storage_key,
        size_bytes=len(content),
    )
    try:
        project = await projects.create_project_with_baseline(
            project_code=details.project_code,
            name=details.name,
            location=details.location,
            start_date=details.start_date,
            end_date=details.end_date,
            latitude=details.latitude,
            longitude=details.longitude,
            status=details.status,
            document=document,
            creator_id=creator.id,
        )
    except IntegrityError as error:
        # Nothing was saved (for example another project took the code meanwhile), so drop the file too.
        await db_session.rollback()
        await document_storage.delete(storage_key)
        raise _project_create_error(error) from None
    except Exception:
        await db_session.rollback()
        await document_storage.delete(storage_key)
        raise

    await db_session.refresh(document)
    project_id = project.id  # a failed schedule save rolls back the session and expires `project`
    response = ProjectDetailResponse(**_project_response(project).model_dump(), pert_cpm=_pert_cpm_baseline(document))
    response.schedule_import = await _auto_import_schedule(project_id, project.start_date, filename, content, current_user.username, db_session)
    index.changed(project_id)
    on_project = dict(target_type="project", target_id=project_id)
    await audit.record(db_session, audit.PROJECT_CREATED, current_user, **on_project, details={"project_code": response.project_code})
    await audit.record(
        db_session, audit.PERT_CPM_UPLOADED, current_user, **on_project,
        details={"project_code": response.project_code, "filename": filename, "kind": "baseline"},
    )
    return response


# --- Daily Construction Logbook (OCR) -------------------------------------------------------
# The project's site engineer uploads the scanned handwritten Daily Construction Logbook Sheet
# for one date. Gemini reads the scan itself into the form's fields (one call); the backend
# checks the answer and keeps every value with a confidence, and free-text values with a
# suggested correction beside them. Nothing is saved unless the reading succeeds. The CL No. and
# the "Others (Specify)" rows below the review threshold must be corrected or confirmed by the
# site engineer before the logbook can be verified (the other values are kept as read); a verified logbook is never replaced or edited. Admins, managers and site
# engineers who can open the project may view its logbooks (LOGBOOK_VIEWER_ROLES); contractors
# see only the progress computed from them. Verified logbooks feed the progress, the project
# records (Stage 3) and, through them, the Daily Memorandum and Catch-up Plan (Stage 4).

require_logbook_viewer = require_roles(*LOGBOOK_VIEWER_ROLES)
require_logbook_uploader = require_roles(*LOGBOOK_UPLOADER_ROLES)
require_logbook_editor = require_roles(*LOGBOOK_EDITOR_ROLES)
LOGBOOK_SCAN_TYPES = ("pdf", "jpg", "jpeg", "png")
# Both reading models were overloaded (Google's 503), so the site engineer simply tries again later.
GEMINI_BUSY = "Gemini is busy right now. Nothing was saved; please try again in a few minutes."


def _logbook_data(logbook: DailyLogbook) -> dict:
    return logbook.reviewed_data if logbook.reviewed_data is not None else logbook.extracted_data


def _logbook_summary(logbook: DailyLogbook, document: DocumentMetadata) -> dict:
    return dict(
        id=str(logbook.id),
        project_id=str(logbook.project_id),
        log_date=logbook.log_date,
        cl_no=logbook.cl_no,
        status=logbook.status,
        values_to_review=0 if logbook.status == "verified" else len(values_needing_review(_logbook_data(logbook))),
        uploaded_by=logbook.uploaded_by,
        uploaded_at=logbook.created_at,
        verified_by=logbook.verified_by,
        verified_at=logbook.verified_at,
        file=LogbookFileResponse(
            file_id=str(document.file_id),
            filename=document.filename,
            content_type=media_type_for(document.storage_key or ""),
            size_bytes=document.size_bytes or 0,
        ),
    )


def _logbook_response(logbook: DailyLogbook, document: DocumentMetadata) -> DailyLogbookResponse:
    return DailyLogbookResponse(
        **_logbook_summary(logbook, document),
        data=_logbook_data(logbook),
        extracted=logbook.extracted_data,
        ocr_text=logbook.ocr_text,
        extraction_issues=list(logbook.extraction_issues or []),
        extraction_model=logbook.extraction_model,
        reviewed_by=logbook.reviewed_by,
        updated_at=logbook.updated_at,
        review_threshold=REVIEW_THRESHOLD,
    )


def _cl_no(data: dict) -> str | None:
    return (data.get("clNo") or {}).get("value") or None


@router.get("/projects/{project_id}/logbooks", response_model=list[DailyLogbookSummaryResponse])
async def list_daily_logbooks(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_logbook_viewer),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[DailyLogbookSummaryResponse]:
    project = await _accessible_project(project_id, current_user, db_session)
    rows = await DailyLogbookRepository(db_session).list_for_project(project.id)
    return [DailyLogbookSummaryResponse(**_logbook_summary(logbook, document)) for logbook, document in rows]


@router.post("/projects/{project_id}/logbooks", response_model=DailyLogbookResponse, status_code=201)
async def upload_daily_logbook(
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    log_date: str = Form(...),
    replace_draft: bool = Form(False),
    current_user: CurrentUser = Depends(require_logbook_uploader),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
    reader: LogbookReader | OcrLogbookReader = Depends(get_logbook_reader),
) -> DailyLogbookResponse:
    """Read a scanned logbook into a draft (a site engineer only on a project they are a member of)."""
    project = await _accessible_project(project_id, current_user, db_session)
    try:
        day = date.fromisoformat(log_date.strip())
    except ValueError:
        raise HTTPException(status_code=422, detail="Enter the logbook date as YYYY-MM-DD.") from None

    # One logbook per project and date. A verified one is never replaced; an unverified draft
    # only when the site engineer explicitly asks for it.
    logbooks = DailyLogbookRepository(db_session)
    existing = await logbooks.get_by_date(project.id, day)
    if existing is not None and existing[0].status == "verified":
        raise HTTPException(status_code=409, detail=f"A verified logbook already exists for {day.isoformat()}. It cannot be replaced.")
    if existing is not None and not replace_draft:
        raise HTTPException(
            status_code=409,
            detail=f"An unverified logbook already exists for {day.isoformat()}. Review it, or choose to replace the draft with the new scan.",
        )

    filename, file_ext, content = await _read_valid_upload(file)
    if file_ext not in LOGBOOK_SCAN_TYPES:
        raise HTTPException(status_code=400, detail="Upload the scanned logbook as a PDF, JPG or PNG file.")
    if len(content) > MAX_SCAN_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"The scan is larger than {MAX_SCAN_BYTES // (1024 * 1024)} MB. Scan the sheet at a lower resolution and upload it again.",
        )

    # 1. The scan is read (OCR + LLM, or Gemini; nothing is stored yet), then the backend's own checks.
    try:
        answer, extraction_model = await reader.read_with_model(content, file_ext)
    except LogbookReaderBusyError as error:
        logger.warning("Logbook reading busy for project %s: %s", project.id, error)
        raise HTTPException(status_code=503, detail=GEMINI_BUSY) from None
    except LogbookExtractionUnavailableError as error:
        logger.warning("Logbook reading unavailable for project %s: %s", project.id, error)
        raise HTTPException(status_code=503, detail="The extraction service is unavailable right now. Nothing was saved; please try again later.") from None
    data, issues = validate_extraction(answer, log_date=day)

    # 2. Store the original scan, then the logbook and its scan's row in one commit.
    file_id = uuid.uuid4()
    storage_key = f"{DAILY_LOGBOOK}/{file_id}.{file_ext}"
    await document_storage.save(storage_key, content)
    document = DocumentMetadata(
        file_id=file_id, filename=filename, user_id=current_user.username, project_id=project.id,
        document_type=DAILY_LOGBOOK, storage_key=storage_key, size_bytes=len(content),
    )
    logbook = DailyLogbook(
        project_id=project.id, log_date=day, cl_no=_cl_no(data), document_id=file_id, ocr_text=None,
        extracted_data=data, extraction_issues=issues, extraction_model=extraction_model,
        status="needs_review", uploaded_by=current_user.username,
    )
    try:
        logbook = await logbooks.create(document, logbook, replacing=existing)
    except (IntegrityError, LookupError) as error:
        await document_storage.delete(storage_key)
        same_day = isinstance(error, LookupError) or violates_unique(
            error, "uq_daily_logbooks_project_date", "daily_logbooks.project_id", "daily_logbooks.log_date"
        )
        if same_day:
            raise HTTPException(status_code=409, detail=f"Another logbook for {day.isoformat()} was saved at the same time. Reload the page and try again.") from None
        logger.error("Logbook for project %s on %s could not be saved: %s", project.id, day, error.orig)
        raise HTTPException(status_code=500, detail="The logbook could not be saved.") from None
    except Exception:
        await document_storage.delete(storage_key)
        raise
    if existing is not None and existing[1].storage_key:
        await document_storage.delete(existing[1].storage_key)  # the replaced draft's scan
    await db_session.refresh(document)
    return _logbook_response(logbook, document)


async def _project_logbook(
    project_id: uuid.UUID, logbook_id: uuid.UUID, current_user: CurrentUser, db_session: AsyncSession
) -> tuple[DailyLogbook, DocumentMetadata]:
    project = await _accessible_project(project_id, current_user, db_session)
    found = await DailyLogbookRepository(db_session).get(project.id, logbook_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Logbook not found.")
    return found


@router.get("/projects/{project_id}/logbooks/{logbook_id}", response_model=DailyLogbookResponse)
async def get_daily_logbook(
    project_id: uuid.UUID,
    logbook_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_logbook_viewer),
    db_session: AsyncSession = Depends(get_db_session),
) -> DailyLogbookResponse:
    return _logbook_response(*await _project_logbook(project_id, logbook_id, current_user, db_session))


@router.get("/projects/{project_id}/logbooks/{logbook_id}/file")
async def get_daily_logbook_file(
    project_id: uuid.UUID,
    logbook_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_logbook_viewer),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
) -> Response:
    """The original scan, byte for byte (PDF and images open in the browser)."""
    _, document = await _project_logbook(project_id, logbook_id, current_user, db_session)
    content = await document_storage.load(document.storage_key) if document.storage_key else None
    if content is None:
        logger.error("Stored logbook scan is missing for document %s", document.file_id)
        raise HTTPException(status_code=404, detail="The logbook scan could not be found.")
    return _stored_file_response(content, document.storage_key, document.filename)


async def _save_logbook_review(
    project_id: uuid.UUID, logbook_id: uuid.UUID, payload: SaveLogbookReviewRequest,
    current_user: CurrentUser, db_session: AsyncSession, *, verify: bool, matching: "_MatchingStart | None" = None,
) -> DailyLogbookResponse:
    logbook, document = await _project_logbook(project_id, logbook_id, current_user, db_session)
    locked = HTTPException(status_code=409, detail="This logbook is already verified and can no longer be changed.")
    if logbook.status == "verified":
        raise locked
    try:
        data = validate_reviewed_data(payload.data, log_date=logbook.log_date)
    except LogbookDataError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    if verify:
        pending = values_needing_review(data)
        if pending:
            shown = ", ".join(pending[:5]) + (f" and {len(pending) - 5} more" if len(pending) > 5 else "")
            raise HTTPException(
                status_code=409,
                detail=f"{len(pending)} value(s) still need review before the logbook can be verified: {shown}.",
            )
        # A suggestion not accepted by then is not part of the verified values.
        data = without_suggestions(data)
    saved = await DailyLogbookRepository(db_session).save_review(
        logbook, data=data, cl_no=_cl_no(data), reviewer=current_user.username, verify=verify
    )
    if saved is None:
        raise locked
    response = _logbook_response(saved, document)
    if verify and matching is not None:
        # The logbook is verified (committed) whatever happens next. The matching runs after the
        # response (it takes longer than the page may wait); the page follows its status, and a
        # failure only leaves the lines unmatched ("Match again").
        if await _needs_matching(saved, db_session):
            await _start_matching(saved, matching, db_session)
            response.line_matching = "started"
        else:
            response.line_matching = "not_needed"
    return response


@router.put("/projects/{project_id}/logbooks/{logbook_id}", response_model=DailyLogbookResponse)
async def save_daily_logbook_review(
    project_id: uuid.UUID,
    logbook_id: uuid.UUID,
    payload: SaveLogbookReviewRequest,
    current_user: CurrentUser = Depends(require_logbook_editor),
    db_session: AsyncSession = Depends(get_db_session),
) -> DailyLogbookResponse:
    """Save the site engineer's corrections (the logbook stays unverified)."""
    return await _save_logbook_review(project_id, logbook_id, payload, current_user, db_session, verify=False)


@router.post("/projects/{project_id}/logbooks/{logbook_id}/verify", response_model=DailyLogbookResponse)
async def verify_daily_logbook(
    project_id: uuid.UUID,
    logbook_id: uuid.UUID,
    payload: SaveLogbookReviewRequest,
    background_tasks: BackgroundTasks,
    current_user: CurrentUser = Depends(require_logbook_editor),
    db_session: AsyncSession = Depends(get_db_session),
    matcher: LogbookLineMatcher = Depends(get_logbook_matcher),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> DailyLogbookResponse:
    """Save the final values and mark the logbook verified (refused while values need review),
    then start the AI matching of its activity lines to the PERT-CPM in the background (one
    Gemini call; never blocking). The verified logbook is then indexed as a project record."""
    matching = _MatchingStart(matcher, background_tasks, session_factory)
    response = await _save_logbook_review(project_id, logbook_id, payload, current_user, db_session, verify=True, matching=matching)
    index.changed(project_id)
    await audit.record(
        db_session, audit.LOGBOOK_VERIFIED, current_user, target_type="logbook", target_id=logbook_id,
        details={"project_id": str(project_id), "log_date": response.log_date.isoformat()},
    )
    return response


@router.delete("/projects/{project_id}/logbooks/{logbook_id}", response_model=DeletedLogbookResponse)
async def delete_daily_logbook(
    project_id: uuid.UUID,
    logbook_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_logbook_editor),
    db_session: AsyncSession = Depends(get_db_session),
    document_storage: DocumentStorage = Depends(get_document_storage),
) -> DeletedLogbookResponse:
    """Delete an unverified draft and its scan. Verified logbooks are kept."""
    logbook, document = await _project_logbook(project_id, logbook_id, current_user, db_session)
    locked = HTTPException(status_code=409, detail="A verified logbook cannot be deleted.")
    if logbook.status == "verified" or not await DailyLogbookRepository(db_session).delete_draft(logbook):
        raise locked
    if document.storage_key:
        await document_storage.delete(document.storage_key)
    return DeletedLogbookResponse(deleted=str(logbook_id))


# --- Actual progress: matching verified logbook lines to the PERT-CPM ------------------------------
# When a logbook is verified, Gemini matches each activity line to a PERT-CPM activity
# (services/logbook_matching.py), in the background; a failure never blocks the verification ("Match again"). The
# matches are only proposals: the site engineer approves, changes or rejects each one, and only an
# approved match (a link) counts: its logbook date is a work day of the activity. Nothing is typed
# in. Links and matches live in their own tables: the verified logbook is never changed. Progress,
# planned vs. actual and slippage are computed here (services/progress.py), never in the page.

require_progress_editor = require_roles(*PROGRESS_EDITOR_ROLES)


def _logbook_lines(logbook: DailyLogbook) -> list[tuple[str, int, str]]:
    """(category, line index, text) of every activity line in the verified values, in form order."""
    data = logbook.reviewed_data if logbook.reviewed_data is not None else logbook.extracted_data
    activities = (data or {}).get("activities") or {}
    lines = []
    for category in ACTIVITY_CATEGORIES:
        for index, line in enumerate(activities.get(category) or []):
            text = (line or {}).get("value", "") if isinstance(line, dict) else ""
            if text:
                lines.append((category, index, text))
    return lines


def bar_segments(activity: ProjectActivity) -> tuple[tuple[date, date], ...] | None:
    """The stored bar parts as dates (None when the schedule did not come from the bars)."""
    if not activity.bar_segments:
        return None
    return tuple((date.fromisoformat(start), date.fromisoformat(end)) for start, end in activity.bar_segments)


def _planned(activity: ProjectActivity) -> PlannedActivity:
    return PlannedActivity(
        code=activity.code, description=activity.description, duration_days=activity.duration_days,
        planned_start=activity.planned_start, planned_finish=activity.planned_finish, is_critical=activity.is_critical,
        quantity=activity.quantity, unit=activity.unit, amount=activity.amount, segments=bar_segments(activity),
    )


def _link_response(link: LogbookLineLink, codes: set[str]) -> LineLinkResponse:
    return LineLinkResponse(
        id=str(link.id), link_type=link.link_type, activity_code=link.activity_code, completed=bool(link.completed),
        activity_missing=link.link_type == "activity" and link.activity_code not in codes,
        quantity=link.quantity, unit=link.unit,
        entered_by=link.entered_by, entered_at=link.entered_at, updated_by=link.updated_by, updated_at=link.updated_at,
    )


def _match_response(match: LogbookLineMatch) -> LineMatchResponse:
    return LineMatchResponse(
        activity_code=match.activity_code, confidence=match.confidence, reason=match.reason, status_hint=match.status_hint,
        category=match_category(match.activity_code, match.confidence), decision=match.decision, decided_by=match.decided_by,
        model=match.model,
    )


async def _links_response(logbook: DailyLogbook, db_session: AsyncSession) -> LogbookLinksResponse:
    activities = await ProjectActivityRepository(db_session).list_for_project(logbook.project_id)
    codes = {activity.code for activity in activities}
    verified = logbook.status == "verified"
    links = await LogbookLineLinkRepository(db_session).list_for_logbook(logbook.id) if verified else []
    matches = await LogbookLineMatchRepository(db_session).list_for_logbook(logbook.id) if verified else []
    by_line = {(link.category, link.line_index): link for link in links}
    match_by_line = {(match.category, match.line_index): match for match in matches}
    matching_status, matching_error = _matching_state(logbook)
    failed_lines = _line_keys(logbook.matching_failed_lines) if matching_status == "failed" else set()
    return LogbookLinksResponse(
        logbook_id=str(logbook.id),
        log_date=logbook.log_date,
        linkable=verified,
        matched=bool(matches),
        matching_status=matching_status,
        matching_error=matching_error,
        match_threshold=MATCH_THRESHOLD,
        lines=[
            LogbookLineResponse(
                category=category, line_index=index, text=text, states_completion=states_hint("completed", text),
                match=_match_response(match_by_line[(category, index)]) if (category, index) in match_by_line else None,
                link=_link_response(by_line[(category, index)], codes) if (category, index) in by_line else None,
                match_failed=(category, index) in failed_lines,
            )
            for category, index, text in (_logbook_lines(logbook) if verified else [])
        ],
        activities=[
            LinkableActivityResponse(
                code=activity.code, description=activity.description, work_group=activity.work_group,
                planned_start=activity.planned_start, planned_finish=activity.planned_finish,
                unit=activity.unit, quantity=activity.quantity,
            )
            for activity in activities
        ],
    )


def _line_keys(stored: list | None) -> set[tuple[str, int]]:
    """The stored [category, line index] pairs (matching_failed_lines)."""
    return {
        (str(item[0]), int(item[1]))
        for item in stored or []
        if isinstance(item, (list, tuple)) and len(item) == 2 and isinstance(item[1], int)
    }


async def _undecided_lines(logbook: DailyLogbook, db_session: AsyncSession) -> list[LogbookLineInput]:
    """The activity lines the AI may (re)match: not linked, and without a match the site
    engineer decided on (those are never sent again)."""
    links = await LogbookLineLinkRepository(db_session).list_for_logbook(logbook.id)
    matches = await LogbookLineMatchRepository(db_session).list_for_logbook(logbook.id)
    decided = {(link.category, link.line_index) for link in links} | {
        (match.category, match.line_index) for match in matches if match.decision != "pending"
    }
    return [LogbookLineInput(category, index, text) for category, index, text in _logbook_lines(logbook) if (category, index) not in decided]


async def _match_batch(
    logbook: DailyLogbook, batch: list[LogbookLineInput], activities: list[ActivityInput], matcher: LogbookLineMatcher,
    db_session: AsyncSession, *, label: str,
) -> None:
    """One Gemini call for these lines, and their proposals stored at once (one commit). Raises
    LogbookMatchingUnavailableError when the model cannot answer; nothing is stored then."""
    matches, notes = await matcher.match(batch, activities, label=label)
    for note in notes:
        logger.info("Line matching %s: %s", label, note)
    await LogbookLineMatchRepository(db_session).replace_pending(
        logbook.id,
        {(line.category, line.line_index) for line in batch},
        [
            LogbookLineMatch(
                project_id=logbook.project_id, logbook_id=logbook.id, category=match.category, line_index=match.line_index,
                line_text=match.text[:500], activity_code=match.activity_code, confidence=match.confidence, reason=match.reason,
                status_hint=match.status_hint, model=matcher.model_name,
            )
            for match in matches
        ],
    )


# The matching takes longer than a request may wait, so it runs after the response, with its own
# database session, in batches of at most BATCH_SIZE lines (one Gemini call each, one after
# another; each batch is saved as soon as it is answered). Its state is kept on the logbook
# (matching_status): only one run at a time, and a run with no sign of life (start or finished
# batch) for MATCHING_STALE_AFTER (for example the backend restarted) counts as failed and may
# start again. Lines whose batch failed are kept (matching_failed_lines): "Match again" redoes
# only those.

MATCHES_NOT_SAVED = "The matches could not be saved. Try again."


@dataclass(frozen=True)
class _MatchingStart:
    matcher: LogbookLineMatcher
    background_tasks: BackgroundTasks
    session_factory: async_sessionmaker[AsyncSession]


def _matching_state(logbook: DailyLogbook) -> tuple[MatchingStatus, str | None]:
    """The matching status shown to the page: a run cut off before finishing is "failed"."""
    last_seen = logbook.matching_heartbeat_at or logbook.matching_started_at
    if logbook.matching_status == "running" and matching_is_stale(last_seen, datetime.now(timezone.utc)):
        return "failed", MATCHING_STOPPED
    # The database allows only these four values (ck_daily_logbooks_matching_status).
    return cast(MatchingStatus, logbook.matching_status), logbook.matching_error


async def _needs_matching(logbook: DailyLogbook, db_session: AsyncSession) -> bool:
    """The logbook has lines still to match and the PERT-CPM has activities to match them to."""
    return bool(await _undecided_lines(logbook, db_session)) and bool(
        await ProjectActivityRepository(db_session).list_for_project(logbook.project_id)
    )


async def _start_matching(logbook: DailyLogbook, matching: _MatchingStart, db_session: AsyncSession) -> bool:
    """Mark the matching as running and run it after the response. False (nothing started)
    while another run is active."""
    now = datetime.now(timezone.utc)
    started_at = await DailyLogbookRepository(db_session).claim_matching(logbook, now=now, stale_before=now - MATCHING_STALE_AFTER)
    if started_at is None:
        return False
    matching.background_tasks.add_task(run_line_matching, logbook.id, started_at, matching.matcher, matching.session_factory)
    return True


async def run_line_matching(
    logbook_id: uuid.UUID, started_at: datetime, matcher: LogbookLineMatcher, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """The background run: match the lines batch by batch (only the lines that failed last time,
    if any), store each batch's proposals at once, and record "done", or "failed" with a
    plain-language reason and the lines that failed (the technical reason is logged). After
    Gemini's daily limit, the remaining batches are not sent (they would fail too)."""
    async with session_factory() as db_session:
        repository = DailyLogbookRepository(db_session)
        error_message: str | None = None
        failed: list[tuple[str, int]] = []
        sent = 0
        try:
            logbook = await db_session.get(DailyLogbook, logbook_id)
            if logbook is None:
                return
            lines = await _undecided_lines(logbook, db_session)
            redo = _line_keys(logbook.matching_failed_lines)
            if redo:
                lines = [line for line in lines if (line.category, line.line_index) in redo]
            activities = [
                ActivityInput(activity.code, activity.description, activity.work_group)
                for activity in await ProjectActivityRepository(db_session).list_for_project(logbook.project_id)
            ]
            groups = batches(lines) if activities else []
            sent = sum(len(batch) for batch in groups)
            if not await repository.matching_progress(logbook_id, started_at=started_at, failed_lines=[]):
                return  # cut off and started again: the newer run carries on
            quota_reached = False
            for number, batch in enumerate(groups, start=1):
                keys = [(line.category, line.line_index) for line in batch]
                label = f"of logbook {logbook_id}, batch {number}/{len(groups)}"
                if quota_reached:
                    failed += keys
                    continue
                try:
                    await _match_batch(logbook, batch, activities, matcher, db_session, label=label)
                except LogbookMatchingUnavailableError as error:
                    logger.warning("Line matching %s failed (%s): %s", label, error.kind, error)
                    failed += keys
                    quota_reached = error.kind == QUOTA
                    error_message = error.message if quota_reached or error_message is None else error_message
                except Exception as error:  # storing the batch's proposals (rolled back there)
                    await db_session.rollback()
                    logger.warning("Line matching %s could not be saved: %s", label, error)
                    failed += keys
                    error_message = error_message or MATCHES_NOT_SAVED
                if not await repository.matching_progress(logbook_id, started_at=started_at, failed_lines=[list(key) for key in failed]):
                    return
        except Exception as error:  # reading the logbook, or recording the progress
            await db_session.rollback()
            logger.warning("Line matching of logbook %s could not be run: %s", logbook_id, error)
            error_message = error_message or MATCHES_NOT_SAVED
        if error_message and failed and len(failed) < sent:
            error_message = f"{error_message} {len(failed)} of {sent} lines could not be matched; Match again redoes only those."
        try:
            await repository.finish_matching(
                logbook_id, started_at=started_at, error=error_message[:300] if error_message else None,
                failed_lines=[list(key) for key in failed],
            )
        except Exception as error:  # the run then counts as failed once it is stale
            logger.error("Line matching status of logbook %s could not be saved: %s", logbook_id, error)


@router.get("/projects/{project_id}/logbooks/{logbook_id}/links", response_model=LogbookLinksResponse)
async def get_logbook_links(
    project_id: uuid.UUID,
    logbook_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_logbook_viewer),
    db_session: AsyncSession = Depends(get_db_session),
) -> LogbookLinksResponse:
    """The verified logbook's activity lines with the AI's matches and the approved links."""
    logbook, _ = await _project_logbook(project_id, logbook_id, current_user, db_session)
    return await _links_response(logbook, db_session)


def _not_verified() -> HTTPException:
    return HTTPException(status_code=409, detail="Only verified logbooks can be linked to the PERT-CPM. Verify the logbook first.")


@router.post("/projects/{project_id}/logbooks/{logbook_id}/matches", response_model=LogbookLinksResponse)
async def match_logbook_lines(
    project_id: uuid.UUID,
    logbook_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    current_user: CurrentUser = Depends(require_progress_editor),
    db_session: AsyncSession = Depends(get_db_session),
    matcher: LogbookLineMatcher = Depends(get_logbook_matcher),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> LogbookLinksResponse:
    """Start the AI matching on demand ("Match lines" / "Match again"; one Gemini call, in the
    background) and answer at once with matching_status "running". While a run is active,
    nothing new starts. Lines the site engineer already decided on are not changed."""
    logbook, _ = await _project_logbook(project_id, logbook_id, current_user, db_session)
    if logbook.status != "verified":
        raise _not_verified()
    if await _needs_matching(logbook, db_session):
        await _start_matching(logbook, _MatchingStart(matcher, background_tasks, session_factory), db_session)
    return await _links_response(logbook, db_session)


async def _prepare_line_links(
    logbook: DailyLogbook, payloads: list[SaveLineLinkRequest], current_user: CurrentUser, db_session: AsyncSession, *, name_lines: bool
) -> list[tuple[LogbookLineLink, dict | None]]:
    """Check every line link before anything changes, and return the links to save with their
    previous values (None for a new link). The lines' AI matches get the site engineer's decision
    (approved or changed), committed with the links. "not_activity" is refused for new decisions
    (such lines are rejected instead); older links of that type stay readable. With name_lines, an
    error names its line (several lines saved together)."""
    if logbook.status != "verified":
        raise _not_verified()
    lines = {(category, index): text for category, index, text in _logbook_lines(logbook)}
    existing = {(link.category, link.line_index): link for link in await LogbookLineLinkRepository(db_session).list_for_logbook(logbook.id)}
    match_repository = LogbookLineMatchRepository(db_session)
    matches = {(match.category, match.line_index): match for match in await match_repository.list_for_logbook(logbook.id)}
    activities = await ProjectActivityRepository(db_session).list_for_project(logbook.project_id)

    checked: list[tuple[tuple[str, int], dict]] = []
    for payload in payloads:
        key = (payload.category, payload.line_index)

        def refuse(status: int, detail: str) -> HTTPException:
            return HTTPException(status_code=status, detail=f"{key[0]}, line {key[1] + 1}: {detail}" if name_lines else detail)

        if key not in lines:
            raise refuse(404, "This activity line is not on the verified logbook.")
        if any(key == done for done, _ in checked):
            raise refuse(422, "This line is listed more than once.")
        if payload.link_type != "activity":
            raise refuse(422, "Lines that are not PERT-CPM activities are rejected instead.")
        code = (payload.activity_code or "").strip()
        activity = next((a for a in activities if a.code == code), None) or next((a for a in activities if a.code.lower() == code.lower()), None)
        if activity is None:
            raise refuse(422, f'Choose an activity of the PERT-CPM ("{code}" is not one of its codes).' if code else "Choose the PERT-CPM activity of this line.")
        if payload.completed and not states_hint("completed", lines[key]):
            raise refuse(422, "The line does not say that the activity was completed, so it cannot be approved as completed.")
        if payload.quantity is not None and not activity.quantity:
            raise refuse(422, f"Activity {activity.code} has no quantity in the PERT-CPM, so a quantity done cannot be counted. Leave it blank.")
        values: dict = {
            "link_type": "activity", "activity_code": activity.code, "quantity": payload.quantity,
            "unit": activity.unit if payload.quantity is not None else None, "percent": None, "completed": payload.completed,
        }
        checked.append((key, values))

    # Everything is valid: only now are links created or changed.
    changes: list[tuple[LogbookLineLink, dict | None]] = []
    for key, values in checked:
        link = existing.get(key)
        if link is None:
            link = LogbookLineLink(
                project_id=logbook.project_id, logbook_id=logbook.id, category=key[0], line_index=key[1], line_text=lines[key][:500],
                log_date=logbook.log_date, entered_by=current_user.username, updated_by=current_user.username, **values,
            )
            changes.append((link, None))
        else:
            before = link_values(link)
            for name, value in values.items():
                setattr(link, name, value)
            link.updated_by = current_user.username
            changes.append((link, before))
        match = matches.get(key)
        decision = None
        if match is not None:
            decision = "approved" if values["activity_code"] == match.activity_code else "changed"
            match_repository.decide(match, decision, current_user.username)
        await audit.record(
            db_session, audit.LINE_MATCH_APPROVED if decision == "approved" else audit.LINE_MATCH_CHANGED, current_user, commit=False,
            target_type="logbook", target_id=logbook.id,
            details={
                "project_id": str(logbook.project_id), "line": f"{key[0]} {key[1] + 1}", "link_type": values["link_type"],
                "activity_code": values["activity_code"], "ai_activity_code": match.activity_code if match else None,
            },
        )
    return changes


def _concurrent_link_error(error: IntegrityError, logbook: DailyLogbook) -> HTTPException:
    if violates_unique(
        error, "uq_logbook_line_links_line",
        "logbook_line_links.logbook_id", "logbook_line_links.category", "logbook_line_links.line_index",
    ):
        return HTTPException(status_code=409, detail="This line was linked at the same time by someone else. Reload the page and try again.")
    logger.error("Link of logbook %s could not be saved: %s", logbook.id, error.orig)
    return HTTPException(status_code=500, detail="The link could not be saved.")


@router.put("/projects/{project_id}/logbooks/{logbook_id}/links", response_model=LogbookLinksResponse)
async def save_logbook_line_link(
    project_id: uuid.UUID,
    logbook_id: uuid.UUID,
    payload: SaveLineLinkRequest,
    current_user: CurrentUser = Depends(require_progress_editor),
    db_session: AsyncSession = Depends(get_db_session),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> LogbookLinksResponse:
    """Approve a line's match or choose another activity (member site engineer). A line that is
    not PERT-CPM work is rejected instead (POST .../matches/reject)."""
    logbook, _ = await _project_logbook(project_id, logbook_id, current_user, db_session)
    [(link, before)] = await _prepare_line_links(logbook, [payload], current_user, db_session, name_lines=False)
    try:
        await LogbookLineLinkRepository(db_session).save(link, before=before, changed_by=current_user.username)
    except IntegrityError as error:
        raise _concurrent_link_error(error, logbook) from None
    response = await _links_response(logbook, db_session)
    index.changed(logbook.project_id)  # a site record: the progress status is not re-checked
    return response


@router.put("/projects/{project_id}/logbooks/{logbook_id}/links/batch", response_model=LogbookLinksResponse)
async def save_logbook_line_links(
    project_id: uuid.UUID,
    logbook_id: uuid.UUID,
    payload: SaveLineLinksRequest,
    current_user: CurrentUser = Depends(require_progress_editor),
    db_session: AsyncSession = Depends(get_db_session),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> LogbookLinksResponse:
    """Save several lines together ("Approve all proposed"): all are checked first and saved in
    one commit, or none is. The links are site records: the progress status is not re-checked and
    no contractor is notified."""
    logbook, _ = await _project_logbook(project_id, logbook_id, current_user, db_session)
    changes = await _prepare_line_links(logbook, payload.links, current_user, db_session, name_lines=True)
    try:
        await LogbookLineLinkRepository(db_session).save_many(changes, changed_by=current_user.username)
    except IntegrityError as error:
        raise _concurrent_link_error(error, logbook) from None
    response = await _links_response(logbook, db_session)
    index.changed(logbook.project_id)
    return response


@router.post("/projects/{project_id}/logbooks/{logbook_id}/matches/reject", response_model=LogbookLinksResponse)
async def reject_logbook_line_match(
    project_id: uuid.UUID,
    logbook_id: uuid.UUID,
    payload: LineRequest,
    current_user: CurrentUser = Depends(require_progress_editor),
    db_session: AsyncSession = Depends(get_db_session),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> LogbookLinksResponse:
    """Reject the AI's match of a line: the line stays unmatched and counts for nothing. A link it
    had is removed (the history keeps it)."""
    logbook, _ = await _project_logbook(project_id, logbook_id, current_user, db_session)
    if logbook.status != "verified":
        raise _not_verified()
    key = (payload.category, payload.line_index)
    repository = LogbookLineMatchRepository(db_session)
    match = next((item for item in await repository.list_for_logbook(logbook.id) if (item.category, item.line_index) == key), None)
    if match is None:
        raise HTTPException(status_code=404, detail="This line has no suggested match to reject.")
    repository.decide(match, "rejected", current_user.username)
    await audit.record(
        db_session, audit.LINE_MATCH_REJECTED, current_user, commit=False, target_type="logbook", target_id=logbook.id,
        details={"project_id": str(logbook.project_id), "line": f"{key[0]} {key[1] + 1}", "ai_activity_code": match.activity_code},
    )
    links = LogbookLineLinkRepository(db_session)
    link = next((item for item in await links.list_for_logbook(logbook.id) if (item.category, item.line_index) == key), None)
    if link is not None:
        await links.remove(link, changed_by=current_user.username)  # commits the decision too
    else:
        await db_session.commit()
    response = await _links_response(logbook, db_session)
    index.changed(logbook.project_id)  # a site record: the progress status is not re-checked
    return response


@router.delete("/projects/{project_id}/logbooks/{logbook_id}/links/{link_id}", response_model=LogbookLinksResponse)
async def remove_logbook_line_link(
    project_id: uuid.UUID,
    logbook_id: uuid.UUID,
    link_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_progress_editor),
    db_session: AsyncSession = Depends(get_db_session),
    index: ProjectIndexSync = Depends(get_project_index_sync),
) -> LogbookLinksResponse:
    """Undo an approval: the link is removed (the line becomes "not linked"; the history is kept)
    and the line's AI match is back to waiting for a decision."""
    logbook, _ = await _project_logbook(project_id, logbook_id, current_user, db_session)
    if logbook.status != "verified":
        raise _not_verified()
    repository = LogbookLineLinkRepository(db_session)
    link = next((item for item in await repository.list_for_logbook(logbook.id) if item.id == link_id), None)
    if link is None:
        raise HTTPException(status_code=404, detail="Link not found.")
    matches = LogbookLineMatchRepository(db_session)
    match = next((item for item in await matches.list_for_logbook(logbook.id) if (item.category, item.line_index) == (link.category, link.line_index)), None)
    if match is not None:
        matches.decide(match, "pending", None)
    await repository.remove(link, changed_by=current_user.username)
    response = await _links_response(logbook, db_session)
    index.changed(logbook.project_id)  # a site record: the progress status is not re-checked
    return response


# The project's progress status is re-checked (and its contractors notified when it CHANGED to
# far ahead, ahead, behind or critical) whenever it may have changed or is looked at: after an
# SWA is saved or deleted or the PERT-CPM changes, and when the progress is read or a dashboard
# lists the project, so slipping only because days pass is noticed too. Saving or removing a
# logbook line link does NOT re-check it: the links are site records and never change the actual.
# There is no timer or background job. Always called AFTER the route's response is built: a
# failure here is logged, never shown, and never undoes the change that triggered it.


async def record_progress_status(project_id: uuid.UUID, progress: ProjectProgress | None, db_session: AsyncSession) -> None:
    """Store the status of progress computed as of TODAY (Manila). Nothing is evaluated before the
    first SWA is uploaded (without an SWA there is no actual progress)."""
    if progress is None or not progress.has_actual:
        return
    try:
        await ProgressStatusRepository(db_session).record(
            project_id, status=progress.status, as_of=progress.as_of, planned=progress.planned_percent,
            actual=progress.actual_percent, slippage=progress.slippage, message=status_message(progress),
        )
    except Exception as error:
        await db_session.rollback()
        logger.warning("Progress status of project %s could not be updated: %s", project_id, error)


async def update_progress_status(project_id: uuid.UUID, db_session: AsyncSession) -> None:
    """Compute the project's progress as of today (Manila) and record its status."""
    try:
        project = await db_session.get(Project, project_id)
        if project is None:
            return
        progress, _, _ = await load_project_progress(project, db_session, local_time.today())
    except Exception as error:
        await db_session.rollback()
        logger.warning("Progress of project %s could not be computed for its status: %s", project_id, error)
        return
    await record_progress_status(project_id, progress, db_session)


async def refresh_progress_statuses(project_ids: list[uuid.UUID], db_session: AsyncSession) -> None:
    """Re-check the status of each listed project (dashboards)."""
    for project_id in project_ids:
        await update_progress_status(project_id, db_session)


def _approved(link: LogbookLineLink) -> ApprovedMatch:
    """An activity link is an approved match: its logbook date is a work day of the activity (a
    site record: it earns no progress; a quantity or completion stored on it is not used)."""
    return ApprovedMatch(activity_code=link.activity_code or "", log_date=link.log_date, line_text=link.line_text)


async def swa_anchors(project: Project, db_session: AsyncSession, as_of: date | None = None) -> list[SwaAnchor]:
    """The project's uploaded SWAs (on or before as_of when given), oldest first: each one's encoded
    total accomplishment to date and its items' % by activity. The actual comes only from these."""
    uploads = [upload for upload in await SwaUploadRepository(db_session).list_for_project(project.id) if as_of is None or upload.as_of <= as_of]
    if not uploads:
        return []
    bill = await boq_items(project, db_session)
    return [SwaAnchor(upload.as_of, upload.actual_percent, activity_shares(upload.content, bill), upload.filename) for upload in reversed(uploads)]


async def load_project_progress(project: Project, db_session: AsyncSession, as_of: date) -> tuple[ProjectProgress | None, int, date | None]:
    """The project's progress as of a date, with the number of verified logbooks and the latest one."""
    activities = await ProjectActivityRepository(db_session).list_for_project(project.id)
    links = await LogbookLineLinkRepository(db_session).list_activity_links(project.id)
    logbooks = await DailyLogbookRepository(db_session).verified_weather(project.id)
    latest = max(logbooks, default=None)
    progress = project_progress(
        [_planned(a) for a in activities], [_approved(link) for link in links], as_of,
        logbooks=logbooks, project_start=project.start_date, swas=await swa_anchors(project, db_session, as_of),
    )
    return progress, len(logbooks), latest


@router.get("/projects/{project_id}/progress", response_model=ProjectProgressResponse)
async def get_project_progress(
    project_id: uuid.UUID,
    as_of: str | None = None,
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ProjectProgressResponse:
    """Planned vs. actual progress and slippage as of a date (default: today in Manila)."""
    project = await _accessible_project(project_id, current_user, db_session)
    try:
        day = date.fromisoformat(as_of.strip()) if as_of else local_time.today()
    except ValueError:
        raise HTTPException(status_code=422, detail="Enter the as-of date as YYYY-MM-DD.") from None
    progress, verified, latest = await load_project_progress(project, db_session, day)
    thresholds = {"far_ahead": SLIPPAGE_FAR_AHEAD, "ahead": SLIPPAGE_AHEAD, "behind": SLIPPAGE_BEHIND, "critical": SLIPPAGE_CRITICAL}
    if progress is None:
        return ProjectProgressResponse(
            available=False, as_of=day, weighting=None, planned_percent=None, actual_percent=None, slippage=None, status=None,
            thresholds=thresholds, verified_logbooks=verified, last_verified_date=latest, activities=[], curve=[], orphaned=[],
        )
    response = ProjectProgressResponse(
        available=True, as_of=day, weighting=progress.weighting, planned_percent=progress.planned_percent,
        actual_percent=progress.actual_percent, slippage=progress.slippage, status=progress.status, thresholds=thresholds,
        verified_logbooks=verified, last_verified_date=latest,
        activities=[
            ActivityProgressResponse(
                **{key: value for key, value in asdict(row).items() if key not in ("weight", "work_days", "swa_steps")},
                weight_percent=round(row.weight * 100, 2), work_days=len(row.work_days),
            )
            for row in progress.activities
        ],
        curve=[CurvePointResponse(day=point.day, planned=point.planned, actual=point.actual, logbook=point.logbook) for point in progress.curve],
        orphaned=[OrphanedProgressResponse(code=item.code, work_days=item.work_days, last_date=item.last_date) for item in progress.orphaned],
        swa={"as_of": progress.swa.as_of.isoformat(), "actual_percent": progress.swa.total, "filename": progress.swa.filename} if progress.swa else None,
    )
    if current_user.role in LOGBOOK_VIEWER_ROLES:
        # Logbooks are not matched again automatically (Gemini quota): list those still waiting.
        response.unmatched_logbooks = [
            UnmatchedLogbookResponse(id=str(logbook.id), log_date=logbook.log_date)
            for logbook in await DailyLogbookRepository(db_session).never_matched(project.id)
            if _logbook_lines(logbook)
        ]
    # Reading today's progress re-checks the status (only today's: a past or future as_of is a view).
    if day == local_time.today():
        await record_progress_status(project.id, progress, db_session)
    return response


@router.get("/projects/{project_id}/progress/sheet", response_model=ProgressSheetResponse)
async def get_progress_sheet(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(require_workspace_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ProgressSheetResponse:
    """The progress in the official PERT-CPM layout: planned from the baseline, actual from the
    uploaded SWAs only (up to the latest one); the verified logbooks' work days, manpower and
    equipment are site records. Contractors see the numbers and work days but not the logbook
    lines (they see no logbooks)."""
    project = await _accessible_project(project_id, current_user, db_session)
    activities = await ProjectActivityRepository(db_session).list_for_project(project.id)
    baseline = None if activities else await DocumentMetadataRepository(db_session).get_project_document(project.id, PERT_CPM)
    problem = None
    if baseline is not None:
        # A PDF or image baseline cannot be read; an .xlsx/.csv one was not read (uploaded before
        # the automatic import) or could not be (Schedule setup shows why).
        problem = file_type_problem(baseline.filename) or "No schedule has been read from the baseline file yet."
    empty = ProgressSheetResponse(
        available=False, has_baseline=bool(activities) or baseline is not None, schedule_problem=problem, project_name=project.name, location=project.location, duration_days=(project.end_date - project.start_date).days + 1,
        project_start=project.start_date, project_end=project.end_date, first_day=project.start_date,
        total_days=(project.end_date - project.start_date).days + 1, weighting=None,
        latest_verified_date=None, verified_logbooks=0, total_cost=None, periods_from_file=False, schedule_source=None, shows_logbook_lines=False,
        # The blank form: the project's calendar months, no rows and no values yet.
        periods=[asdict(period) for period in blank_periods(project.start_date, project.end_date)], rows=[], planned_percent=[], planned_cumulative=[], planned_amount=None, planned_amount_cumulative=None,
        actual_percent=[], actual_cumulative=[], actual_amount=None, actual_amount_cumulative=None, manpower=[], equipment=[], logbook_days=[],
    )
    if not activities:
        return empty
    values = await DailyLogbookRepository(db_session).verified_values(project.id)
    links = await LogbookLineLinkRepository(db_session).list_activity_links(project.id)
    latest = max(values, default=None)
    today = local_time.today()
    as_of = max(today, latest or today)
    progress = project_progress(
        [_planned(a) for a in activities], [_approved(link) for link in links], as_of,
        logbooks={log_date: weather_clock(data) for log_date, data in values.items()}, project_start=project.start_date,
        swas=await swa_anchors(project, db_session, as_of),
    )
    if progress is None:
        return empty
    stored = await ProjectActivityRepository(db_session).list_periods(project.id)
    sheet = build_sheet(
        project_name=project.name, location=project.location, project_start=project.start_date, project_end=project.end_date,
        activities=[
            SheetActivity(
                code=a.code, item_no=a.item_no, work_group=a.work_group, description=a.description, unit=a.unit, quantity=a.quantity,
                unit_cost=a.unit_cost, amount=a.amount, duration_days=a.duration_days, planned_start=a.planned_start,
                planned_finish=a.planned_finish, is_critical=a.is_critical, segments=bar_segments(a),
            )
            for a in activities
        ],
        saved_periods=[PeriodInput(p.label, p.start_date, p.end_date) for p in stored],
        progress=progress,
        counts=[logbook_counts(log_date, data) for log_date, data in values.items()],
        latest=latest,
        show_lines=current_user.role in LOGBOOK_VIEWER_ROLES,
        manpower_order=MANPOWER_ROLES,
        equipment_order=EQUIPMENT_TYPES,
    )
    return ProgressSheetResponse(
        available=True, has_baseline=True, schedule_problem=None, periods_from_file=bool(stored), schedule_source=activities[0].source,
        shows_logbook_lines=current_user.role in LOGBOOK_VIEWER_ROLES, **asdict(sheet),
    )
