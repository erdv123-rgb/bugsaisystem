import logging
import uuid
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchValue,
    PointStruct,
    VectorParams,
)

from rag_backend.config.settings import get_settings

logger = logging.getLogger(__name__)


class QdrantVectorStoreService:
    """Service for managing vector storage and similarity search with Qdrant."""

    def __init__(self) -> None:
        """Initialize Qdrant client with settings."""
        settings = get_settings()
        self.collection_name = settings.qdrant_collection
        self.client = QdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key,
            timeout=60,
        )

    def ensure_collection(self, vector_size: int) -> None:
        """Ensure the collection exists, create if needed."""
        try:
            collections = self.client.get_collections().collections
            exists = any(c.name == self.collection_name for c in collections)
            if exists:
                return

            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
            )
            logger.info(f"Created Qdrant collection: {self.collection_name}")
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
                payload = {
                    "file_id": file_id,
                    "user_id": user_id,
                    "filename": filename,
                    "chunk_index": idx,
                    "text": chunk,
                }
                if metadata:
                    payload.update(metadata)

                points.append(
                    PointStruct(id=str(uuid.uuid4()), vector=vector, payload=payload)
                )

            self.client.upsert(collection_name=self.collection_name, points=points)
            logger.info(f"Upserted {len(points)} chunks for file {file_id}")
        except Exception as e:
            logger.error(f"Error upserting chunks: {e}")
            raise

    def similarity_search(
        self,
        query_embedding: list[float],
        user_id: str,
        file_id: str | None = None,
        top_k: int = 20,
    ) -> list[dict[str, Any]]:
        """Search for similar documents in the vector store."""
        try:
            conditions = [
                FieldCondition(key="user_id", match=MatchValue(value=user_id)),
            ]

            if file_id:
                conditions.append(
                    FieldCondition(key="file_id", match=MatchValue(value=file_id))
                )

            payload_filter = Filter(
            must=[condition for condition in conditions]  # Explicit list comprehension
        )

            search_result = self.client.query_points(
                collection_name=self.collection_name,
                query_vector=query_embedding,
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
