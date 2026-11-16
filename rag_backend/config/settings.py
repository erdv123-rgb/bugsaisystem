from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# File types that can never be uploaded, even if added to ALLOWED_FILE_TYPES by mistake.
BLOCKED_FILE_TYPES = frozenset(
    {
        "exe", "dll", "com", "bat", "cmd", "msi", "scr", "ps1", "sh", "bash",
        "js", "mjs", "vbs", "jar", "py", "php", "html", "htm", "svg",
    }
)

# Secrets shorter than this are rejected outside development.
MIN_SECRET_LENGTH = 16


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "document-rag-backend"
    app_env: str = Field(default="development", alias="APP_ENV")

    database_url: str = Field(alias="DATABASE_URL")

    qdrant_url: str = Field(alias="QDRANT_URL")
    qdrant_api_key: str | None = Field(default=None, alias="QDRANT_API_KEY")
    # The project knowledge index (Stage 3): the project records (the only Qdrant collection).
    qdrant_project_collection: str = Field(default="project_records", alias="QDRANT_PROJECT_COLLECTION")
    # Pause between batches of 100 embedded project records (the Gemini free tier allows 100
    # embedded texts per minute); 0 for a provider without such a limit.
    project_index_batch_pause_seconds: float = Field(default=60, ge=0, alias="PROJECT_INDEX_BATCH_PAUSE_SECONDS")

    google_api_key: str = Field(alias="GOOGLE_API_KEY")
    cohere_api_key: str = Field(alias="COHERE_API_KEY")

    gemini_embedding_model: str = Field(
        default="models/gemini-embedding-001", alias="GEMINI_EMBEDDING_MODEL"
    )
    gemini_chat_model: str = Field(default="gemini-flash-latest", alias="GEMINI_CHAT_MODEL")
    # Thinking tokens for the logbook line matching only (0: no thinking, which keeps the call
    # fast; -1: the model decides). Raise it if the model refuses 0.
    gemini_matching_thinking_budget: int = Field(default=0, ge=-1, alias="GEMINI_MATCHING_THINKING_BUDGET")
    # The model writing the memoranda (Daily Memorandum, Catch-up Plan); empty: GEMINI_CHAT_MODEL.
    # Its thinking tokens; empty: the model's default (0: no thinking, faster; -1: the model decides).
    gemini_dss_model: str | None = Field(default=None, alias="GEMINI_DSS_MODEL")
    gemini_dss_thinking_budget: int | None = Field(default=None, ge=-1, alias="GEMINI_DSS_THINKING_BUDGET")
    # The sender of every memorandum letter (its signature block): the office, not the manager
    # who sent it (the manager's username is kept in the database only).
    eco_office_name: str = Field(default="Engineering and Construction Office", alias="ECO_OFFICE_NAME")
    eco_official_email: str = Field(default="", alias="ECO_OFFICIAL_EMAIL")

    # Daily Logbook reading. "gemini" (the default): Gemini reads the scan image itself
    # (services/logbook_extraction.py). "ocr": the scan is read by the OCR engines of
    # LOGBOOK_OCR_ENGINES, and the OCR text is placed into the form's fields (with the suggested
    # corrections) by the LLM of LOGBOOK_LLM_PROVIDER (services/logbook_ocr.py).
    logbook_reader: str = Field(default="gemini", pattern="^(ocr|gemini)$", alias="LOGBOOK_READER")
    # LOGBOOK_READER=gemini: when GEMINI_CHAT_MODEL answers 503 (overloaded), this model reads the
    # scan once instead, with this thinking level (minimal, low, medium, high). Empty: no fallback.
    logbook_fallback_model: str = Field(default="gemini-4-hydrogen", alias="LOGBOOK_FALLBACK_MODEL")
    logbook_fallback_thinking_level: str = Field(
        default="low", pattern="^(minimal|low|medium|high)$", alias="LOGBOOK_FALLBACK_THINKING_LEVEL"
    )
    # The OCR engines, tried in this order until one reads the scan: gemini, mistral.
    logbook_ocr_engines: str = Field(default="gemini", alias="LOGBOOK_OCR_ENGINES")
    # Gemini as an OCR engine only (it transcribes the scan; GOOGLE_API_KEY). Several models,
    # comma-separated: the next is tried when one is overloaded, refuses or is too slow.
    gemini_ocr_model: str = Field(default="gemini-3.8-flash,gemini-3.5-flash", alias="GEMINI_OCR_MODEL")
    # The LLM that places the OCR text into the form's fields: openai (OPENAI_API_KEY,
    # OPENAI_MODEL), groq (GROQ_API_KEY, GROQ_MODEL) or gemini (GOOGLE_API_KEY,
    # LOGBOOK_GEMINI_LLM_MODEL, through Gemini's OpenAI-compatible API).
    logbook_llm_provider: str = Field(default="openai", pattern="^(openai|groq|gemini)$", alias="LOGBOOK_LLM_PROVIDER")
    logbook_gemini_llm_model: str = Field(default="gemini-3.5-flash", alias="LOGBOOK_GEMINI_LLM_MODEL")
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-5.4-mini", alias="OPENAI_MODEL")
    # OpenAI reasoning effort: none, minimal, low, medium or high (empty: the model's default).
    openai_reasoning_effort: str | None = Field(default="low", alias="OPENAI_REASONING_EFFORT")
    mistral_api_key: str | None = Field(default=None, alias="MISTRAL_API_KEY")
    mistral_ocr_model: str = Field(default="mistral-ocr-latest", alias="MISTRAL_OCR_MODEL")
    groq_api_key: str | None = Field(default=None, alias="GROQ_API_KEY")
    groq_model: str = Field(default="openai/gpt-oss-120b", alias="GROQ_MODEL")
    # gpt-oss reasoning effort on Groq: low, medium or high.
    groq_reasoning_effort: str = Field(default="medium", pattern="^(low|medium|high)$", alias="GROQ_REASONING_EFFORT")


    # Shared secret between the Next.js server and this backend (X-API-Key header).
    api_key: str | None = Field(default=None, alias="API_KEY")
    # Secret used to sign user login sessions.
    auth_secret_key: str | None = Field(default=None, alias="AUTH_SECRET_KEY")
    session_ttl_hours: int = Field(default=12, ge=1, le=168, alias="SESSION_TTL_HOURS")

    # Security monitoring (Stage 7). After LOCKOUT_MAX_ATTEMPTS wrong passwords in a row an account
    # is locked for LOCKOUT_SECONDS (an admin can unlock it earlier). Sign-in attempts are limited
    # per client IP and API requests per signed-in user (per minute; 429 above the limit). Audit
    # log entries older than AUDIT_RETENTION_DAYS are deleted automatically.
    lockout_max_attempts: int = Field(default=5, ge=1, le=100, alias="LOCKOUT_MAX_ATTEMPTS")
    lockout_seconds: int = Field(default=30, ge=1, le=86400, alias="LOCKOUT_SECONDS")
    login_rate_limit_per_minute: int = Field(default=10, ge=1, le=10000, alias="LOGIN_RATE_LIMIT_PER_MINUTE")
    api_rate_limit_per_minute: int = Field(default=300, ge=1, le=100000, alias="API_RATE_LIMIT_PER_MINUTE")
    audit_retention_days: int = Field(default=365, ge=1, le=3650, alias="AUDIT_RETENTION_DAYS")

    # Sign in with Google (OpenID Connect). Optional: Google sign-in is offered only when
    # all three are set. The client secret is used by this backend only.
    google_client_id: str | None = Field(default=None, alias="GOOGLE_CLIENT_ID")
    google_client_secret: str | None = Field(default=None, alias="GOOGLE_CLIENT_SECRET")
    google_redirect_uri: str | None = Field(default=None, alias="GOOGLE_REDIRECT_URI")

    # Browsers never call the backend directly (the Next.js server proxies every request),
    # so CORS is off by default. Only set this if a browser app must call the backend itself.
    cors_origins: str = Field(default="", alias="CORS_ORIGINS")
    max_upload_size_mb: int = Field(default=50, ge=1, le=500, alias="MAX_UPLOAD_SIZE_MB")
    allowed_file_types: str = Field(
        default="pdf,docx,doc,txt,pptx,xlsx,csv,jpg,jpeg,png", alias="ALLOWED_FILE_TYPES"
    )
    # Where original project files (for example PERT-CPM uploads) are kept. In Docker this
    # is the persistent document_files volume (/app/storage/documents).
    document_storage_dir: str = Field(default="storage/documents", alias="DOCUMENT_STORAGE_DIR")

    # Project map and weather. Open-Meteo and OpenStreetMap Nominatim need no API key.
    # Nominatim's usage policy asks every application to identify itself in the User-Agent;
    # add a contact (website or e-mail) here for a deployed system.
    geocoding_user_agent: str = Field(
        default="ConstructionManagementSystem/1.0 (thesis project)", alias="GEOCODING_USER_AGENT"
    )
    weather_cache_minutes: int = Field(default=10, ge=1, le=180, alias="WEATHER_CACHE_MINUTES")
    # The dashboard Alerts check every project's forecast, so they accept an older one.
    weather_alert_cache_minutes: int = Field(default=60, ge=1, le=360, alias="WEATHER_ALERT_CACHE_MINUTES")

    @field_validator("app_env")
    @classmethod
    def _normalize_app_env(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("gemini_dss_model", "gemini_dss_thinking_budget", "mistral_api_key", "groq_api_key", "openai_api_key", "openai_reasoning_effort", mode="before")
    @classmethod
    def _empty_is_unset(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    @property
    def logbook_ocr_engine_list(self) -> list[str]:
        """The configured OCR engines in order (unknown names and repeats are ignored)."""
        known = ("gemini", "mistral")
        names = [name.strip().lower() for name in self.logbook_ocr_engines.split(",")]
        return [name for name in dict.fromkeys(names) if name in known] or ["gemini"]

    @property
    def gemini_ocr_model_list(self) -> list[str]:
        models = [name.strip() for name in self.gemini_ocr_model.split(",")]
        return [name for name in dict.fromkeys(models) if name] or ["gemini-3.5-flash"]

    @property
    def dss_model(self) -> str:
        """The model writing the memoranda: GEMINI_DSS_MODEL, else GEMINI_CHAT_MODEL."""
        return (self.gemini_dss_model or "").strip() or self.gemini_chat_model

    @property
    def is_development(self) -> bool:
        return self.app_env == "development"

    @property
    def google_oauth_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret and self.google_redirect_uri)

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def allowed_file_type_list(self) -> list[str]:
        types = [t.strip().lstrip(".").lower() for t in self.allowed_file_types.split(",")]
        return [t for t in dict.fromkeys(types) if t and t not in BLOCKED_FILE_TYPES]

    def startup_problems(self) -> list[str]:
        """Return reasons the backend must refuse to start (empty when it may start)."""
        if self.is_development:
            return []
        problems: list[str] = []
        for name, value in (("API_KEY", self.api_key), ("AUTH_SECRET_KEY", self.auth_secret_key)):
            if not value:
                problems.append(f"{name} must be set when APP_ENV is '{self.app_env}'.")
            elif value.startswith("change-me") or len(value) < MIN_SECRET_LENGTH:
                problems.append(
                    f"{name} must be a real secret of at least {MIN_SECRET_LENGTH} characters, "
                    "not the placeholder from .env.example."
                )
        return problems


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
