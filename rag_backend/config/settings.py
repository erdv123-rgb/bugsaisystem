from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "document-rag-backend"
    app_env: str = Field(default="development", alias="APP_ENV")

    database_url: str = Field(alias="DATABASE_URL")

    qdrant_url: str = Field(alias="QDRANT_URL")
    qdrant_api_key: str | None = Field(default=None, alias="QDRANT_API_KEY")
    qdrant_collection: str = Field(default="documents", alias="QDRANT_COLLECTION")

    google_api_key: str = Field(alias="GOOGLE_API_KEY")
    cohere_api_key: str = Field(alias="COHERE_API_KEY")
    llama_cloud_api_key: str = Field(alias="LLAMA_CLOUD_API_KEY")

    gemini_embedding_model: str = Field(
        default="models/gemini-embedding-001", alias="GEMINI_EMBEDDING_MODEL"
    )
    gemini_chat_model: str = Field(default="gemini-1.5-flash", alias="GEMINI_CHAT_MODEL")

    chunk_size: int = Field(default=1200, alias="CHUNK_SIZE")
    chunk_overlap: int = Field(default=120, alias="CHUNK_OVERLAP")
    top_k_retrieval: int = Field(default=20, alias="TOP_K_RETRIEVAL")
    top_k_rerank: int = Field(default=5, alias="TOP_K_RERANK")

    api_key: str | None = Field(default=None, alias="API_KEY")
    cors_origins: str = Field(default="http://localhost:3000", alias="CORS_ORIGINS")
    max_upload_size_mb: int = Field(default=50, alias="MAX_UPLOAD_SIZE_MB")
    allowed_file_types: str = Field(
        default="pdf,docx,doc,txt,pptx,xlsx,csv,jpg,jpeg,png", alias="ALLOWED_FILE_TYPES"
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
