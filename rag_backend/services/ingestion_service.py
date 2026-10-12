import logging
import asyncio
from pathlib import Path
from dataclasses import asdict, dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from rag_backend.database.repositories import DocumentMetadataRepository
from rag_backend.services.embedding_service import ChunkEmbeddingService
from rag_backend.services.errors import EmptyDocumentError
from rag_backend.services.parser_service import LlamaParseService
from rag_backend.services.vector_store_service import QdrantVectorStoreService

logger = logging.getLogger(__name__)


@dataclass
class IngestionResult:
    file_id: str
    filename: str
    user_id: str
    chunks_stored: int


class DocumentIngestionService:
    def __init__(
        self,
        db_session: AsyncSession,
        parser_service: LlamaParseService,
        chunk_embedding_service: ChunkEmbeddingService,
        vector_store_service: QdrantVectorStoreService,
    ) -> None:
        self.repository = DocumentMetadataRepository(db_session)
        self.parser_service = parser_service
        self.chunk_embedding_service = chunk_embedding_service
        self.vector_store_service = vector_store_service

    async def ingest_file_path(self, file_path: str, user_id: str) -> IngestionResult:
        """Ingest a document from a file path."""
        try:
            filename = Path(file_path).name
            markdown = await asyncio.to_thread(self.parser_service.parse_file, file_path)
            logger.info(f"Parsed file: {filename}")
            return await self._persist_and_index(markdown, filename, user_id)
        except Exception as e:
            logger.error(f"Error ingesting file {file_path}: {e}")
            raise

    async def ingest_file_bytes(
        self,
        content: bytes,
        filename: str,
        user_id: str,
    ) -> IngestionResult:
        """Ingest a document from bytes."""
        try:
            markdown = await asyncio.to_thread(
                self.parser_service.parse_bytes, content, filename
            )
            logger.info(f"Parsed bytes for: {filename}")
            return await self._persist_and_index(markdown, filename, user_id)
        except Exception as e:
            logger.error(f"Error ingesting bytes for {filename}: {e}")
            raise

    async def _persist_and_index(
        self,
        markdown: str,
        filename: str,
        user_id: str,
    ) -> IngestionResult:
        """Persist document metadata and index chunks."""
        metadata_row = await self.repository.create_document(filename=filename, user_id=user_id)
        file_id = str(metadata_row.file_id)

        try:
            logger.info(f"Created document metadata: {file_id}")
            chunk_records = await asyncio.to_thread(
                self.chunk_embedding_service.split_markdown, markdown
            )
            chunk_texts = [c.text for c in chunk_records]
            chunk_metadata = [c.metadata for c in chunk_records]

            if not chunk_texts:
                raise EmptyDocumentError(f"No chunks extracted from {filename}")

            embeddings = await asyncio.to_thread(
                self.chunk_embedding_service.embed_texts, chunk_texts
            )
            logger.info(f"Generated embeddings for {len(chunk_texts)} chunks")

            await asyncio.to_thread(
                self.vector_store_service.upsert_chunks,
                file_id,
                user_id,
                filename,
                chunk_texts,
                embeddings,
                chunk_metadata,
            )

            result = IngestionResult(
                file_id=file_id,
                filename=filename,
                user_id=user_id,
                chunks_stored=len(chunk_texts),
            )
            logger.info(f"Successfully ingested {filename}: {len(chunk_texts)} chunks stored")
            return result
        except Exception as e:
            logger.error(f"Error persisting and indexing document {filename}: {e}")
            try:
                await asyncio.to_thread(self.vector_store_service.delete_file, file_id)
            except Exception as cleanup_error:
                logger.error(f"Failed to clean up vector chunks for {file_id}: {cleanup_error}")
            await self.repository.delete_document(metadata_row.file_id)
            raise

    @staticmethod
    def as_dict(result: IngestionResult) -> dict:
        """Convert IngestionResult to dictionary."""
        return asdict(result)
