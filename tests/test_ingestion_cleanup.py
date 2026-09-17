import uuid

import pytest

from rag_backend.services.ingestion_service import DocumentIngestionService


class FakeRepository:
    def __init__(self) -> None:
        self.file_id = uuid.uuid4()
        self.deleted: list[uuid.UUID] = []

    async def create_document(self, filename: str, user_id: str) -> object:
        return type("Metadata", (), {"file_id": self.file_id})()

    async def delete_document(self, file_id: uuid.UUID) -> None:
        self.deleted.append(file_id)


class FailingEmbeddingService:
    def split_markdown(self, _: str) -> list[object]:
        raise RuntimeError("embedding preparation failed")


class TrackingVectorStore:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def delete_file(self, file_id: str) -> None:
        self.deleted.append(file_id)


@pytest.mark.asyncio
async def test_failed_indexing_removes_metadata_and_vectors() -> None:
    repository = FakeRepository()
    vector_store = TrackingVectorStore()
    service = DocumentIngestionService(
        db_session=None,  # type: ignore[arg-type]
        parser_service=None,  # type: ignore[arg-type]
        chunk_embedding_service=FailingEmbeddingService(),  # type: ignore[arg-type]
        vector_store_service=vector_store,  # type: ignore[arg-type]
    )
    service.repository = repository  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match="embedding preparation failed"):
        await service._persist_and_index("content", "notes.txt", "user-1")

    assert len(repository.deleted) == 1
    assert vector_store.deleted == [str(repository.deleted[0])]
