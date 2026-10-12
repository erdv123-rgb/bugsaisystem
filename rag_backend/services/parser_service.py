import logging
from pathlib import Path
from tempfile import NamedTemporaryFile

from llama_parse import LlamaParse

from rag_backend.config.settings import get_settings
from rag_backend.services.errors import EmptyDocumentError

logger = logging.getLogger(__name__)


class LlamaParseService:
    def __init__(self) -> None:
        settings = get_settings()
        self.parser = LlamaParse(
            api_key=settings.llama_cloud_api_key,
            result_type="markdown",
            parsing_instruction=(
                "Read and transcribe everything visible in the document, including text, "
                "letters, numbers, symbols, layout, headings, bullet points, numbered "
                "lists, tables, and spacing. Preserve the source exactly as detected. "
                "Do not correct spelling, characters, numbers, grammar, formatting, or "
                "any other content. Do not infer missing or unclear information. "
                "Represent the detected layout as markdown without changing the content."
            ),
            auto_mode=True,
        )

    def parse_file(self, file_path: str) -> str:
        """Parse a file from disk."""
        try:
            docs = self.parser.load_data(file_path)
            if not docs:
                raise EmptyDocumentError("LlamaParse returned no content.")
            result = "\n\n".join([doc.text for doc in docs if getattr(doc, "text", "")])
            if not result.strip():
                raise EmptyDocumentError("LlamaParse returned no readable text.")
            logger.info(f"Successfully parsed file: {file_path}")
            return result
        except Exception as e:
            logger.error(f"Error parsing file {file_path}: {e}")
            raise

    def parse_bytes(self, content: bytes, filename: str) -> str:
        """Parse file content from bytes."""
        try:
            suffix = Path(filename).suffix or ".bin"
            with NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
                temp_file.write(content)
                temp_file.flush()
                temp_path = temp_file.name
            
            try:
                result = self.parse_file(temp_path)
    
                logger.info(f"Successfully parsed bytes for: {filename}")
                return result
            finally:
                # Clean up temp file
                try:
                    Path(temp_path).unlink()
                except Exception as e:
                    logger.warning(f"Failed to delete temp file {temp_path}: {e}")
        except Exception as e:
            logger.error(f"Error parsing bytes for {filename}: {e}")
            raise
