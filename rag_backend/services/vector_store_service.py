import logging
import threading
import uuid
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)

from rag_backend.config.settings import get_settings
from rag_backend.services.errors import VectorStoreConfigError

logger = logging.getLogger(__name__)

# Payload fields used to filter every search. Keyword indexes keep filtered search fast
# as the collection grows. Qdrant builds them in place on an existing collection,
# so no re-indexing or collection recreation is required.
INDEXED_PAYLOAD_FIELDS = ("user_id", "file_id")


class QdrantVectorStoreService:
    """Service for managing vector storage and similarity search with Qdrant.

    One instance is shared by the whole backend process (QdrantClient is thread-safe),
    so the collection check runs once instead of on every request.
    """

    def __init__(self, client: QdrantClient | None = None) -> None:
        """Initialize Qdrant client with settings (or use the given client, e.g. in tests)."""
        settings = get_settings()
        self.collection_name = settings.qdrant_collection
        self.client = client or QdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key or None,
            timeout=60,
        )
        self._lock = threading.Lock()
        self._ready_vector_size: int | None = None

    def ping(self) -> None:
        """Raise if Qdrant is unreachable."""
        self.client.get_collections()

    def collection_exists(self) -> bool:
        if self._ready_vector_size is not None:
            return True
        return self.client.collection_exists(self.collection_name)

    def ensure_collection(self, vector_size: int) -> None:
        """Ensure the collection exists with the right vector size and payload indexes."""
        with self._lock:
            if self._ready_vector_size == vector_size:
                return
            try:
                if not self.client.collection_exists(self.collection_name):
                    self.client.create_collection(
                        collection_name=self.collection_name,
                        vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
                    )
                    logger.info(f"Created Qdrant collection: {self.collection_name}")

                info = self.client.get_collection(self.collection_name)
                vectors = info.config.params.vectors
                existing_size = getattr(vectors, "size", None)
                if existing_size != vector_size:
                    raise VectorStoreConfigError(
                        f"Qdrant collection '{self.collection_name}' stores vectors of size "
                        f"{existing_size}, but the embedding model produces size {vector_size}. "
                        "Use a new QDRANT_COLLECTION name or re-create the collection after "
                        "changing the embedding model."
                    )

                existing_indexes = set((info.payload_schema or {}).keys())
                for field in INDEXED_PAYLOAD_FIELDS:
                    if field not in existing_indexes:
                        self.client.create_payload_index(
                            collection_name=self.collection_name,
                            field_name=field,
                            field_schema=PayloadSchemaType.KEYWORD,
                        )
                        logger.info(f"Created Qdrant payload index on '{field}'")

                self._ready_vector_size = vector_size
            except Exception as e:
                logger.error(f"Error ensuring collection: {e}")
                raise

    def upsert_chunks(
        self,
        file_id: str,
        user_id: str,
        filename: str,
        chunks: list[str],
        embeddings: list[list[float]],
        chunk_metadata: list[dict[str, Any]],
    ) -> None:
        """Upsert document chunks into the vector store."""
        if not chunks or not embeddings:
            logger.warning("No chunks or embeddings to upsert")
            return

        try:
            # Validate lengths match
            min_len = min(len(chunks), len(embeddings), len(chunk_metadata))
            if len(chunks) != min_len or len(embeddings) != min_len or len(chunk_metadata) != min_len:
                logger.warning(
                    f"Length mismatch: chunks={len(chunks)}, "
                    f"embeddings={len(embeddings)}, metadata={len(chunk_metadata)}. "
                    f"Using minimum length: {min_len}"
                )
                chunks = chunks[:min_len]
                embeddings = embeddings[:min_len]
                chunk_metadata = chunk_metadata[:min_len]

            self.ensure_collection(vector_size=len(embeddings[0]))

            points: list[PointStruct] = []
            for idx, (chunk, vector, metadata) in enumerate(
                zip(chunks, embeddings, chunk_metadata)
            ):
                payload: dict[str, Any] = dict(metadata) if metadata else {}
                # Ownership fields are set last so chunk metadata can never override them.
                payload.update(
                    {
                        "file_id": file_id,
                        "user_id": user_id,
                        "filename": filename,
                        "chunk_index": idx,
                        "text": chunk,
                    }
                )

                points.append(
                    PointStruct(id=str(uuid.uuid4()), vector=vector, payload=payload)
                )

            self.client.upsert(collection_name=self.collection_name, points=points)
            logger.info(f"Upserted {len(points)} chunks for file {file_id}")
        except Exception as e:
            logger.error(f"Error upserting chunks: {e}")
            # Re-check the collection next time in case it was removed externally.
            self._ready_vector_size = None
            raise

    def similarity_search(
        self,
        query_embedding: list[float],
        user_id: str,
        file_id: str | None = None,
        top_k: int = 20,
    ) -> list[dict[str, Any]]:
        """Search for similar documents in the vector store, scoped to one user."""
        try:
            if not self.collection_exists():
                # Nothing has been indexed yet, so there is nothing to search.
                return []

            conditions = [
                FieldCondition(key="user_id", match=MatchValue(value=user_id)),
            ]

            if file_id:
                conditions.append(
                    FieldCondition(key="file_id", match=MatchValue(value=file_id))
                )

            payload_filter = Filter(must=conditions)

            search_result = self.client.query_points(
                collection_name=self.collection_name,
                query=query_embedding,
                query_filter=payload_filter,
                limit=top_k,
                with_payload=True,
                with_vectors=False,
            ).points

            output: list[dict[str, Any]] = []
            for item in search_result:
                output.append(
                    {
                        "id": item.id,
                        "score": item.score,
                        "payload": item.payload or {},
                    }
                )

            return output
        except Exception as e:
            logger.error(f"Error performing similarity search: {e}")
            raise

    def delete_file(self, file_id: str) -> None:
        """Remove all chunks belonging to a document from Qdrant."""
        try:
            if not self.collection_exists():
                return
            self.client.delete(
                collection_name=self.collection_name,
                points_selector=FilterSelector(
                    filter=Filter(
                        must=[FieldCondition(key="file_id", match=MatchValue(value=file_id))]
                    )
                ),
            )
        except Exception as e:
            logger.error(f"Error deleting chunks for file {file_id}: {e}")
            raise
