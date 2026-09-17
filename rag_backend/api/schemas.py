from pydantic import BaseModel, Field


class IngestResponse(BaseModel):
    file_id: str
    filename: str
    user_id: str
    chunks_stored: int


class QueryRequest(BaseModel):
    query: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    file_id: str | None = None


class QueryResponseModel(BaseModel):
    answer: str
    contexts: list[str]
