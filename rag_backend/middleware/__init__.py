from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader

from rag_backend.config.settings import get_settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def verify_api_key(api_key: str = Depends(api_key_header)) -> str:
    """Verify API key from X-API-Key header. Falls back to environment variable for testing."""
    settings = get_settings()
    
    # For development, allow requests without API key if not set in config
    if not settings.api_key:
        return "default"
    
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing API key. Provide X-API-Key header.",
        )
    
    if api_key != settings.api_key:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid API key.",
        )
    
    return api_key
