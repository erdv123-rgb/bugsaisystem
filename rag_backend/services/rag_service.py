from dataclasses import dataclass
import asyncio

from rag_backend.config.settings import get_settings
from rag_backend.services.embedding_service import ChunkEmbeddingService
from rag_backend.services.llm_service import GeminiChatService
from rag_backend.services.rerank_service import CohereRerankService
from rag_backend.services.vector_store_service import QdrantVectorStoreService

NO_DOCUMENTS_MESSAGE = "No documents have been uploaded yet."


@dataclass
class QueryResponse:
    answer: str
    contexts: list[str]


class DocumentRAGService:
    def __init__(
        self,
        embedding_service: ChunkEmbeddingService,
        vector_store_service: QdrantVectorStoreService,
        rerank_service: CohereRerankService,
        llm_service: GeminiChatService,
    ) -> None:
        settings = get_settings()
        self.top_k_retrieval = settings.top_k_retrieval
        self.top_k_rerank = settings.top_k_rerank
        self.embedding_service = embedding_service
        self.vector_store_service = vector_store_service
        self.rerank_service = rerank_service
        self.llm_service = llm_service

    async def query(self, query: str, user_id: str, file_id: str | None = None) -> QueryResponse:
        if not await asyncio.to_thread(self.vector_store_service.collection_exists):
            return QueryResponse(answer=NO_DOCUMENTS_MESSAGE, contexts=[])

        query_embedding = await asyncio.to_thread(self.embedding_service.embed_query, query)

        retrieved = await asyncio.to_thread(
            self.vector_store_service.similarity_search,
            query_embedding,
            user_id,
            file_id,
            self.top_k_retrieval,
        )

        candidate_contexts = [
            item["payload"].get("text", "")
            for item in retrieved
            if item.get("payload", {}).get("text")
        ]

        if not candidate_contexts:
            return QueryResponse(
                answer="No relevant context found for this query under your document scope.",
                contexts=[],
            )

        reranked = await asyncio.to_thread(
            self.rerank_service.rerank,
            query,
            candidate_contexts,
            self.top_k_rerank,
        )

        # Validate rerank indices are within bounds
        top_contexts = [
            candidate_contexts[item["index"]]
            for item in reranked
            if 0 <= item["index"] < len(candidate_contexts)
        ]

        answer = await asyncio.to_thread(
            self.llm_service.answer_question, query, top_contexts
        )
        return QueryResponse(answer=answer, contexts=top_contexts)
