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

## Workflow (Phase 5, LangGraph)

The answering steps above run as a LangGraph graph (`backend/app/rag/graph.py`).
Every answer lists the nodes that ran in `steps`, which makes each decision traceable.

```mermaid
graph TD
    START([question]) --> validate
    validate -- "no question or no accessible documents" --> abstain
    validate -- ok --> analyze
    analyze --> retrieve
    retrieve --> rerank
    rerank -- "best score >= MIN_RETRIEVAL_SCORE" --> generate
    rerank -- "weak, first attempt" --> rewrite_query
    rewrite_query --> retrieve
    rerank -- "weak after retry" --> abstain
    generate --> check_citations
    check_citations -- "verified citations" --> respond
    check_citations -- "unverified, first attempt (with feedback)" --> generate
    check_citations -- "LLM says insufficient, or unverified twice" --> abstain
    respond --> END([answer + sources])
    abstain --> END2([refusal])
```

Limits: at most 2 retrieval attempts and 2 generation attempts, so the graph always ends.
`analyze` and `rerank` are simple for now; Phase 6 adds LLM query rewriting and a cross-encoder.

This file will be expanded phase by phase.
