"""Shapes of the LLM's outputs and of the answer we return."""

from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["answered", "insufficient_evidence"]


# ---------- what the LLM returns (validated; anything else is rejected) ----------

class LLMCitation(BaseModel):
    source_id: str
    quote: str


class LLMClaim(BaseModel):
    text: str
    citations: list[LLMCitation] = Field(default_factory=list)


class LLMConflict(BaseModel):
    description: str
    source_ids: list[str] = Field(default_factory=list)


class LLMOutput(BaseModel):
    status: Status
    claims: list[LLMClaim] = Field(default_factory=list)
    conflicts: list[LLMConflict] = Field(default_factory=list)
    explanation: str = ""
    # Older single-answer format, still accepted: one answer with its citations.
    answer: str = ""
    citations: list[LLMCitation] = Field(default_factory=list)

    def claim_list(self) -> list[LLMClaim]:
        if self.claims:
            return [c for c in self.claims if c.text.strip()]
        if self.answer.strip():
            return [LLMClaim(text=self.answer, citations=self.citations)]
        return []


class EvidenceVerdict(BaseModel):
    sufficient: bool
    missing: str = ""


class ClaimCheck(BaseModel):
    claim: int
    supported: bool
    reason: str = ""


class ClaimChecks(BaseModel):
    results: list[ClaimCheck] = Field(default_factory=list)


# ---------- what the API returns ----------

class Citation(BaseModel):
    source_id: str
    chunk_id: str
    document: str
    document_id: str
    page: int | None
    section: str | None
    quote: str
    effective_date: str | None = None
    status: str = "active"


class Claim(BaseModel):
    text: str
    citations: list[Citation]


class ConflictSource(BaseModel):
    source_id: str
    document: str
    document_id: str
    effective_date: str | None
    status: str


class Conflict(BaseModel):
    description: str
    sources: list[ConflictSource]


class RetrievedSource(BaseModel):
    source_id: str
    chunk_id: str
    document: str
    page: int | None
    section: str | None
    score: float
    rerank_score: float | None = None
    effective_date: str | None = None
    status: str = "active"


class RagAnswer(BaseModel):
    status: Status
    answer: str | None
    claims: list[Claim] = Field(default_factory=list)       # the answer, sentence by sentence, with evidence
    citations: list[Citation]                               # every verified citation, without duplicates
    conflicts: list[Conflict] = Field(default_factory=list)  # documents that disagree
    warnings: list[str] = Field(default_factory=list)        # for example: a cited document is superseded
    explanation: str | None
    sources: list[RetrievedSource]
    steps: list[str] = Field(default_factory=list)          # workflow nodes that ran, for debugging
