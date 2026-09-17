from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from rag_backend.api.schemas import IngestResponse, QueryRequest, QueryResponseModel
from rag_backend.config.settings import get_settings
from rag_backend.database.postgres import get_db_session
from rag_backend.middleware import verify_api_key
from rag_backend.services.embedding_service import ChunkEmbeddingService
from rag_backend.services.ingestion_service import DocumentIngestionService
from rag_backend.services.llm_service import GeminiChatService
from rag_backend.services.parser_service import LlamaParseService
from rag_backend.services.rag_service import DocumentRAGService
from rag_backend.services.rerank_service import CohereRerankService
from rag_backend.services.vector_store_service import QdrantVectorStoreService

router = APIRouter(prefix="/api/v1", tags=["rag"])


def get_parser_service() -> LlamaParseService:
    return LlamaParseService()


def get_embedding_service() -> ChunkEmbeddingService:
    return ChunkEmbeddingService()


def get_vector_store_service() -> QdrantVectorStoreService:
    return QdrantVectorStoreService()


def get_rerank_service() -> CohereRerankService:
    return CohereRerankService()


def get_llm_service() -> GeminiChatService:
    return GeminiChatService()


@router.post("/documents/ingest", response_model=IngestResponse)
async def ingest_document(
    user_id: str = Form(...),
    file: UploadFile = File(...),
    db_session: AsyncSession = Depends(get_db_session),
    parser_service: LlamaParseService = Depends(get_parser_service),
    embedding_service: ChunkEmbeddingService = Depends(get_embedding_service),
    vector_store_service: QdrantVectorStoreService = Depends(get_vector_store_service),
    _: str = Depends(verify_api_key),
) -> IngestResponse:
    settings = get_settings()
    
    # Validate file is not empty
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    
    # Validate file size
    file_size_mb = len(content) / (1024 * 1024)
    if file_size_mb > settings.max_upload_size_mb:
        raise HTTPException(
            status_code=413,
            detail=f"File size exceeds limit of {settings.max_upload_size_mb}MB.",
        )
    
    # Validate file type
    if file.filename:
        file_ext = file.filename.split(".")[-1].lower()
        allowed_types = settings.allowed_file_types.split(",")
        if file_ext not in allowed_types:
            raise HTTPException(
                status_code=400,
                detail=f"File type .{file_ext} not allowed. Allowed types: {', '.join(allowed_types)}",
            )

    ingestion_service = DocumentIngestionService(
        db_session=db_session,
        parser_service=parser_service,
        chunk_embedding_service=embedding_service,
        vector_store_service=vector_store_service,
    )

    result = await ingestion_service.ingest_file_bytes(
        content=content,
        filename=file.filename or "uploaded_document",
        user_id=user_id,
    )

    return IngestResponse(**DocumentIngestionService.as_dict(result))


@router.post("/query", response_model=QueryResponseModel)
async def query_documents(
    payload: QueryRequest,
    embedding_service: ChunkEmbeddingService = Depends(get_embedding_service),
    vector_store_service: QdrantVectorStoreService = Depends(get_vector_store_service),
    rerank_service: CohereRerankService = Depends(get_rerank_service),
    llm_service: GeminiChatService = Depends(get_llm_service),
    _: str = Depends(verify_api_key),
) -> QueryResponseModel:
    rag_service = DocumentRAGService(
        embedding_service=embedding_service,
        vector_store_service=vector_store_service,
        rerank_service=rerank_service,
        llm_service=llm_service,
    )

    result = await rag_service.query(
        query=payload.query,
        user_id=payload.user_id,
        file_id=payload.file_id,
    )

    return QueryResponseModel(answer=result.answer, contexts=result.contexts)
