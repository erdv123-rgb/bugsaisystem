import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rag_backend.database.models import DocumentMetadata


class DocumentMetadataRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_document(self, filename: str, user_id: str) -> DocumentMetadata:
        document = DocumentMetadata(filename=filename, user_id=user_id)
        self.session.add(document)
        await self.session.commit()
        await self.session.refresh(document)
        return document

    async def get_document_by_id(
        self, file_id: uuid.UUID, user_id: str
    ) -> DocumentMetadata | None:
        stmt = select(DocumentMetadata).where(
            DocumentMetadata.file_id == file_id,
            DocumentMetadata.user_id == user_id,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def delete_document(self, file_id: uuid.UUID) -> None:
        document = await self.session.get(DocumentMetadata, file_id)
        if document is not None:
            await self.session.delete(document)
            await self.session.commit()
