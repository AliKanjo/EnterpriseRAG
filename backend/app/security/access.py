"""Who may see which documents.

Retrieval never runs without an AccessScope. The list of document ids comes from
PostgreSQL (Phase 8) and is put into the Qdrant query itself, so chunks of
documents the user may not read are never returned, not even to be filtered later.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class AccessScope:
    user_id: str
    allowed_document_ids: frozenset[str]

    @classmethod
    def for_documents(cls, user_id: str, document_ids: "list[str] | set[str] | frozenset[str]") -> "AccessScope":
        return cls(user_id=user_id, allowed_document_ids=frozenset(document_ids))
