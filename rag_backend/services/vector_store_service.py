import logging

from qdrant_client import QdrantClient

from rag_backend.config.settings import get_settings

logger = logging.getLogger(__name__)


class QdrantVectorStoreService:
    """The shared Qdrant connection. The project records collection (services/project_records.py)
    uses its client; the health check and the admin overview use ping.

    One instance is shared by the whole backend process (QdrantClient is thread-safe).
    """

    def __init__(self, client: QdrantClient | None = None) -> None:
        """Initialize Qdrant client with settings (or use the given client, e.g. in tests)."""
        settings = get_settings()
        self.client = client or QdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key or None,
            timeout=60,
        )

    def ping(self) -> None:
        """Raise if Qdrant is unreachable."""
        self.client.get_collections()
