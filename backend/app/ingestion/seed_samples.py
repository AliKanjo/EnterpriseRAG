"""Load the sample documents into the configured Qdrant collection.

Run from the backend folder:
    python -m app.ingestion.seed_samples

Uses data/sample_documents/metadata.json for department, effective date and status.
Document ids are derived from the file name, so running it again replaces the old copies.
"""

import hashlib
import json
from pathlib import Path

from app.dependencies import get_embedder, get_vector_store
from app.ingestion.pipeline import ingest_file
from app.retrieval.indexing import index_document

DOCUMENTS = Path(__file__).resolve().parents[3] / "data" / "sample_documents"


def document_id_for(filename: str) -> str:
    return "doc_" + hashlib.sha256(filename.encode()).hexdigest()[:12]


def main() -> None:
    metadata = json.loads((DOCUMENTS / "metadata.json").read_text())
    embedder, store = get_embedder(), get_vector_store()
    for path in sorted(DOCUMENTS.glob("*.txt")):
        info = metadata.get(path.name, {})
        chunks = ingest_file(
            path, document=path.name, document_id=document_id_for(path.name),
            department=info.get("department", "General"), effective_date=info.get("effective_date"),
            status=info.get("status", "active"),
        )
        count = index_document(chunks, embedder, store)
        print(f"{path.name}: {count} chunks ({info.get('status', 'active')})")


if __name__ == "__main__":
    main()
