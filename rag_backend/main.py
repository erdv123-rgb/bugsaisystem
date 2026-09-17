from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from rag_backend.api.routes import router as rag_router
from rag_backend.database.postgres import SessionLocal
from rag_backend.config.settings import get_settings

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield


app = FastAPI(title="Document RAG Backend", version="1.0.0", lifespan=lifespan)

# Add CORS middleware
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(rag_router)


@app.get("/health")
async def health() -> dict[str, str]:
    """Enhanced health check that verifies database and external service connectivity."""
    try:
        # Check PostgreSQL connection
        async with SessionLocal() as session:
            await session.execute(text("SELECT 1"))
        
        # Check if Qdrant is accessible (basic check)
        from rag_backend.services.vector_store_service import QdrantVectorStoreService
        try:
            vector_store = QdrantVectorStoreService()
            vector_store.client.get_collections()
        except Exception as e:
            logger.warning(f"Qdrant health check failed: {e}")
            return {
                "status": "degraded",
                "database": "ok",
                "vector_store": "error",
            }
        
        return {
            "status": "healthy",
            "database": "ok",
            "vector_store": "ok",
        }
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        raise HTTPException(
            status_code=503,
            detail=f"Service unhealthy: {str(e)}",
        )
