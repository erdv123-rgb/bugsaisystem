import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader

from rag_backend.config.settings import get_settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def verify_api_key(api_key: str | None = Depends(api_key_header)) -> str:
    """Verify the API key from the X-API-Key header.

    Requests are only allowed without a key when API_KEY is unset and APP_ENV is
    "development". Startup refuses to run outside development without API_KEY
    (see rag_backend.main), so this bypass cannot reach production.
    """
    settings = get_settings()

    if not settings.api_key:
        if settings.app_env == "development":
            return "development"
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API authentication is not configured.",
        )

    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing API key. Provide X-API-Key header.",
        )

    if not secrets.compare_digest(api_key.encode(), settings.api_key.encode()):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid API key.",
        )

    return api_key
