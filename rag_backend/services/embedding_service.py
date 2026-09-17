from dataclasses import dataclass
import logging

from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_text_splitters import MarkdownHeaderTextSplitter, MarkdownTextSplitter

from rag_backend.config.settings import get_settings

logger = logging.getLogger(__name__)


@dataclass
class ChunkRecord:
    text: str
    metadata: dict


class ChunkEmbeddingService:
    def __init__(self) -> None:
        settings = get_settings()
        self.chunk_size = settings.chunk_size
        self.chunk_overlap = settings.chunk_overlap

        self.embeddings = GoogleGenerativeAIEmbeddings(
            model=settings.gemini_embedding_model,
            google_api_key=settings.google_api_key,
        )

        self.header_splitter = MarkdownHeaderTextSplitter(
            headers_to_split_on=[
                ("#", "h1"),
                ("##", "h2"),
                ("###", "h3"),
                ("####", "h4"),
            ]
        )
        self.markdown_splitter = MarkdownTextSplitter(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
        )

    def split_markdown(self, markdown_text: str) -> list[ChunkRecord]:
        """Split markdown into chunks with metadata."""
        try:
            header_docs = self.header_splitter.split_text(markdown_text)
            chunk_records: list[ChunkRecord] = []

            for doc in header_docs:
                sub_chunks = self.markdown_splitter.split_text(doc.page_content)
                for chunk in sub_chunks:
                    clean_text = chunk.strip()
                    if not clean_text:
                        continue
                    chunk_records.append(
                        ChunkRecord(text=clean_text, metadata=dict(doc.metadata) if doc.metadata else {})
                    )

            return chunk_records
        except Exception as e:
            logger.error(f"Error splitting markdown: {e}")
            raise

    def embed_texts(self, chunks: list[str]) -> list[list[float]]:
        """Embed multiple text chunks."""
        if not chunks:
            return []
        try:
            return self.embeddings.embed_documents(chunks)
        except Exception as e:
            logger.error(f"Error embedding texts: {e}")
            raise

    def embed_query(self, query: str) -> list[float]:
        """Embed a single query."""
        try:
            return self.embeddings.embed_query(query)
        except Exception as e:
            logger.error(f"Error embedding query: {e}")
            raise
