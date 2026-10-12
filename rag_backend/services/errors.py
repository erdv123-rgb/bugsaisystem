class EmptyDocumentError(ValueError):
    """Raised when no readable text could be extracted from an uploaded document."""


class VectorStoreConfigError(RuntimeError):
    """Raised when the existing Qdrant collection does not match the current settings."""
