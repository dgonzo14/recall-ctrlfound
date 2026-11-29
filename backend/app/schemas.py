from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .config import DEFAULT_COLLECTION, DOCUMENT_ID_PATTERN


class IndexJob(BaseModel):
    event_type: Literal["document.uploaded"] = "document.uploaded"
    document_id: str = Field(pattern=DOCUMENT_ID_PATTERN)
    filename: str = Field(min_length=1)
    job_id: UUID | None = None
    # Give earlier messages without a collection a destination.
    collection: str = DEFAULT_COLLECTION


class Document(BaseModel):
    document_id: str
    filename: str
    page_count: int
    passage_count: int
    skipped_pages: list[int] = Field(default_factory=list)
    indexed_at: str
    pipeline_id: str
    status: Literal["ready", "needs_reupload"] = "ready"


class IngestResponse(BaseModel):
    document: Document
    duplicate: bool
    message: str


class DocumentStatus(BaseModel):
    status: Literal["unconfirmed", "pending", "ready", "failed"]
    document: Document | None = None
    message: str | None = None


class DocumentList(BaseModel):
    documents: list[Document]
    passage_count: int


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=3, ge=1, le=10, strict=True)
    document_id: str | None = Field(default=None, pattern=DOCUMENT_ID_PATTERN)
    rerank: bool = Field(default=False, strict=True)

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Enter a question containing some text.")
        return value


class SearchResult(BaseModel):
    passage_id: str
    document_id: str
    text: str
    filename: str
    page_number: int
    score: float


class SearchResponse(BaseModel):
    question: str
    results: list[SearchResult]
    message: str
