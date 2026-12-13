"""Qdrant wrapper: create the collection, store chunks, search and delete."""

import math
import uuid
from dataclasses import dataclass

from qdrant_client import QdrantClient, models

from app.ingestion.models import Chunk
from app.retrieval import sparse
from app.security.access import AccessScope

DENSE = "dense"
SPARSE = "sparse"
_NAMESPACE = uuid.UUID("6f1c2d5e-3b7a-4e0a-9c55-0d1f2a7b9c11")


def point_id(chunk_id: str) -> str:
    """Qdrant needs a UUID or integer id, so derive a stable one from the chunk id.

    The same chunk always maps to the same id, so re-indexing overwrites cleanly.
    """
    return str(uuid.uuid5(_NAMESPACE, chunk_id))


@dataclass
class SearchHit:
    chunk_id: str
    score: float  # semantic (cosine) similarity between question and chunk, 0 to 1
    text: str
    document: str
    document_id: str
    page: int | None
    section: str | None
    department: str
    rerank_score: float | None = None  # cross-encoder relevance, 0 to 1 (set by the reranker)
    effective_date: str | None = None
    status: str = "active"


def make_client(url: str) -> QdrantClient:
    """Where the vectors live, from QDRANT_URL:

    - 'http://...' or 'https://...': a Qdrant server (Docker or cloud);
    - ':memory:': a temporary in-process database (tests);
    - anything else: a folder on this computer, used without a server (one process at a time).
    """
    if url == ":memory:":
        return QdrantClient(location=":memory:")
    if url.startswith(("http://", "https://")):
        return QdrantClient(url=url)
    return QdrantClient(path=url)


def _sparse_document_vector(text: str) -> models.SparseVector:
    indices, values = sparse.encode_document(text)
    return models.SparseVector(indices=indices, values=values)


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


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
                vectors_config={DENSE: models.VectorParams(size=self.dimension, distance=models.Distance.COSINE)},
                sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
            )
        else:
            params = self.client.get_collection(self.collection).config.params
            vectors = params.vectors if isinstance(params.vectors, dict) else {}
            if DENSE not in vectors or not params.sparse_vectors or SPARSE not in params.sparse_vectors:
                raise RuntimeError(
                    f"Collection '{self.collection}' uses an older layout without hybrid search. "
                    "Delete it (or set QDRANT_COLLECTION to a new name) and re-upload the documents."
                )
            if vectors[DENSE].size != self.dimension:
                raise RuntimeError(
                    f"Collection '{self.collection}' has vectors of size {vectors[DENSE].size}, "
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
                vector={DENSE: vector, SPARSE: _sparse_document_vector(chunk.text)},
                payload={
                    "chunk_id": chunk.chunk_id,
                    "document_id": chunk.metadata.document_id,
                    "document_name": chunk.metadata.document,
                    "page": chunk.metadata.page,
                    "department": chunk.metadata.department,
                    "section": chunk.metadata.section,
                    "chunk_index": chunk.metadata.chunk_index,
                    "chunk_text": chunk.text,
                    "effective_date": chunk.metadata.effective_date,
                    "status": chunk.metadata.status,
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

    def set_document_metadata(self, document_id: str, **values) -> None:
        """Change payload fields (for example status) on every chunk of a document."""
        self.client.set_payload(
            self.collection,
            payload=values,
            points=models.Filter(
                must=[models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id))]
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
        query_text: str | None = None,
    ) -> list[SearchHit]:
        """Nearest chunks, restricted to the documents in `scope`.

        With `query_text`, runs hybrid search: semantic and keyword results are
        combined with Reciprocal Rank Fusion. The returned `score` is always the
        semantic similarity, so it means the same thing with or without hybrid.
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
        access_filter = models.Filter(must=must)

        if query_text:
            indices, values = sparse.encode_query(query_text)
            prefetch = [models.Prefetch(query=query_vector, using=DENSE, limit=top_k * 2, filter=access_filter)]
            if indices:
                prefetch.append(
                    models.Prefetch(
                        query=models.SparseVector(indices=indices, values=values),
                        using=SPARSE,
                        limit=top_k * 2,
                        filter=access_filter,
                    )
                )
            response = self.client.query_points(
                self.collection,
                prefetch=prefetch,
                query=models.FusionQuery(fusion=models.Fusion.RRF),
                query_filter=access_filter,  # applied again on the fused result, as a safety net
                limit=top_k,
                with_payload=True,
                with_vectors=[DENSE],
            )
            scores = [_cosine(query_vector, p.vector[DENSE]) for p in response.points]
        else:
            response = self.client.query_points(
                self.collection,
                query=query_vector,
                using=DENSE,
                query_filter=access_filter,
                limit=top_k,
                with_payload=True,
            )
            scores = [p.score for p in response.points]

        return [
            SearchHit(
                chunk_id=p.payload["chunk_id"],
                score=score,
                text=p.payload["chunk_text"],
                document=p.payload["document_name"],
                document_id=p.payload["document_id"],
                page=p.payload["page"],
                section=p.payload["section"],
                department=p.payload["department"],
                effective_date=p.payload.get("effective_date"),
                status=p.payload.get("status", "active"),
            )
            for p, score in zip(response.points, scores)
        ]
