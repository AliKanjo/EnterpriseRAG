"""Qdrant wrapper: create the collection, store chunks, search and delete."""

import uuid
from dataclasses import dataclass

from qdrant_client import QdrantClient, models

from app.ingestion.models import Chunk
from app.security.access import AccessScope

_NAMESPACE = uuid.UUID("6f1c2d5e-3b7a-4e0a-9c55-0d1f2a7b9c11")


def point_id(chunk_id: str) -> str:
    """Qdrant needs a UUID or integer id, so derive a stable one from the chunk id.

    The same chunk always maps to the same id, so re-indexing overwrites cleanly.
    """
    return str(uuid.uuid5(_NAMESPACE, chunk_id))


@dataclass
class SearchHit:
    chunk_id: str
    score: float
    text: str
    document: str
    document_id: str
    page: int | None
    section: str | None
    department: str


def make_client(url: str) -> QdrantClient:
    """':memory:' gives a temporary in-process database (tests); otherwise a server URL."""
    if url == ":memory:":
        return QdrantClient(location=":memory:")
    return QdrantClient(url=url)


class VectorStore:
    def __init__(self, client: QdrantClient, collection: str, dimension: int):
        self.client = client
        self.collection = collection
        self.dimension = dimension

    def ensure_collection(self) -> None:
        """Create the collection and its filter indexes if they do not exist yet."""
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=models.VectorParams(size=self.dimension, distance=models.Distance.COSINE),
            )
        else:
            existing = self.client.get_collection(self.collection).config.params.vectors
            if existing.size != self.dimension:
                raise RuntimeError(
                    f"Collection '{self.collection}' has vectors of size {existing.size}, "
                    f"but the embedding model produces {self.dimension}. Use a new collection and re-index."
                )
        for field in ("document_id", "department"):
            self.client.create_payload_index(
                self.collection, field_name=field, field_schema=models.PayloadSchemaType.KEYWORD
            )

    def upsert_chunks(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("chunks and vectors must have the same length")
        points = [
            models.PointStruct(
                id=point_id(chunk.chunk_id),
                vector=vector,
                payload={
                    "chunk_id": chunk.chunk_id,
                    "document_id": chunk.metadata.document_id,
                    "document_name": chunk.metadata.document,
                    "page": chunk.metadata.page,
                    "department": chunk.metadata.department,
                    "section": chunk.metadata.section,
                    "chunk_index": chunk.metadata.chunk_index,
                    "chunk_text": chunk.text,
                },
            )
            for chunk, vector in zip(chunks, vectors)
        ]
        for start in range(0, len(points), 128):
            self.client.upsert(self.collection, points=points[start : start + 128])

    def delete_document(self, document_id: str) -> None:
        self.client.delete(
            self.collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id))]
                )
            ),
        )

    def count_document(self, document_id: str) -> int:
        return self.client.count(
            self.collection,
            count_filter=models.Filter(
                must=[models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id))]
            ),
            exact=True,
        ).count

    def list_document_ids(self) -> set[str]:
        """Every document id in the collection (development access only)."""
        ids: set[str] = set()
        offset = None
        while True:
            points, offset = self.client.scroll(
                self.collection, limit=256, offset=offset, with_payload=["document_id"], with_vectors=False
            )
            ids.update(p.payload["document_id"] for p in points)
            if offset is None:
                return ids

    def search(
        self,
        query_vector: list[float],
        scope: AccessScope,
        *,
        top_k: int = 5,
        department: str | None = None,
    ) -> list[SearchHit]:
        """Nearest chunks, restricted to the documents in `scope`.

        An empty scope returns nothing: access is denied by default.
        """
        if not scope.allowed_document_ids:
            return []
        must = [
            models.FieldCondition(
                key="document_id", match=models.MatchAny(any=sorted(scope.allowed_document_ids))
            )
        ]
        if department:
            must.append(models.FieldCondition(key="department", match=models.MatchValue(value=department)))
        response = self.client.query_points(
            self.collection,
            query=query_vector,
            query_filter=models.Filter(must=must),
            limit=top_k,
            with_payload=True,
        )
        return [
            SearchHit(
                chunk_id=p.payload["chunk_id"],
                score=p.score,
                text=p.payload["chunk_text"],
                document=p.payload["document_name"],
                document_id=p.payload["document_id"],
                page=p.payload["page"],
                section=p.payload["section"],
                department=p.payload["department"],
            )
            for p in response.points
        ]
