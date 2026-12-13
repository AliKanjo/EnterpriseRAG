# Architecture

React frontend -> FastAPI backend -> RAG layer (LangGraph: retrieve, rerank, evidence check, generate, citation check) -> Qdrant (vectors + chunks) and PostgreSQL (users, permissions, documents, conversations).

Key rules:
- Document-level permissions are enforced inside the Qdrant query, never after it.
- Documents are untrusted input and are never treated as instructions.
- The system refuses to answer when evidence is insufficient.

## Vector storage (Phase 3)

- Embeddings: `BAAI/bge-small-en-v1.5` (384 dimensions, cosine). Questions get the bge search instruction prefix; documents do not.
- Arabic later: switch `EMBEDDING_MODEL` to a multilingual model such as `BAAI/bge-m3` and re-index into a new collection (the vector size changes, and the app refuses to mix sizes).
- Each Qdrant point id is a UUID derived from the chunk id, so re-indexing overwrites instead of duplicating.
- Payload: chunk_id, document_id, document_name, page, department, section, chunk_index, chunk_text.
- Search always takes an `AccessScope` (the user's allowed document ids). The filter is part of the Qdrant query; an empty scope returns nothing.

## Answering (Phase 4)

1. Retrieve the top-K chunks the user may read.
2. If the best score is below `MIN_RETRIEVAL_SCORE`, refuse without calling the LLM.
3. Send the question and the chunks, wrapped in `<source id="S1" ...>` tags, to the LLM. Tags inside document text are neutralised so a document cannot break out of its block.
4. The LLM must return JSON (`status`, `answer`, `citations`, `explanation`), validated with Pydantic.
5. Each citation must name a retrieved source and quote text that really appears in it; invalid citations are dropped.
6. An answer with no verified citation is turned into a refusal.

This file will be expanded phase by phase.
