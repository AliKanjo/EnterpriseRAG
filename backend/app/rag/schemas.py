"""Shapes of the LLM's output and of the answer we return."""

from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["answered", "insufficient_evidence"]


class LLMCitation(BaseModel):
    source_id: str
    quote: str


class LLMOutput(BaseModel):
    """What the model must return (validated; anything else is rejected)."""

    status: Status
    answer: str = ""
    citations: list[LLMCitation] = Field(default_factory=list)
    explanation: str = ""


class Citation(BaseModel):
    source_id: str
    chunk_id: str
    document: str
    document_id: str
    page: int | None
    section: str | None
    quote: str


class RetrievedSource(BaseModel):
    source_id: str
    chunk_id: str
    document: str
    page: int | None
    section: str | None
    score: float
    rerank_score: float | None = None


class RagAnswer(BaseModel):
    status: Status
    answer: str | None
    citations: list[Citation]
    explanation: str | None
    sources: list[RetrievedSource]
    steps: list[str] = Field(default_factory=list)  # workflow nodes that ran, for debugging
