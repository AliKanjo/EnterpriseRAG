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

## Advanced retrieval (Phase 6)

- Hybrid search: each chunk has a dense vector (`dense`) and a keyword vector (`sparse`, BM25-style term
  weights with Qdrant's IDF). Both searches run with the same access filter and are merged with Reciprocal
  Rank Fusion. The `score` kept on each hit is still the semantic similarity.
- Query rewriting (`analyze`): the LLM turns the question into 1 to 3 search queries (one per topic), searched
  together with the original question. If the call fails, only the original question is searched. Rewriting
  never changes the access scope.
- Multi-document: each query's results are reranked against that query, and the final top-K takes the best
  result of each query in turn, so a question about two topics keeps evidence for both.
- Reranking: a cross-encoder orders the candidates. Its score is not used to refuse (see docs/evaluation.md).
- Metadata filter: `department` can be passed to `/chat/ask`; it is added to the Qdrant filter.
- Collections from before Phase 6 must be re-created (the app detects the old layout and says so).

## Reliability (Phase 7)

```mermaid
graph TD
    rerank -- "score >= MIN_RETRIEVAL_SCORE" --> check_evidence
    rerank -- weak --> retry_or_abstain[rewrite_query once, then abstain]
    check_evidence -- sufficient --> generate
    check_evidence -- insufficient --> retry_or_abstain
    generate --> check_citations
    check_citations -- "every claim has a real quote" --> verify_claims
    check_citations -- otherwise --> regenerate[generate again once with feedback, then abstain]
    verify_claims -- "all claims supported" --> respond
    verify_claims -- otherwise --> regenerate
```

- Independent evidence check (`check_evidence`): a separate LLM call that only judges whether the passages contain
  the answer. It never writes the answer, and the generator's own confidence is never used as proof.
- Claims: the answer is a list of one-sentence claims, each with its own citations. `check_citations` checks in code
  that every claim quotes a retrieved source word for word. `verify_claims` asks the LLM whether each quote actually
  states its claim (a real quote can still be misused). A claim missing from the verifier's reply counts as unsupported.
- Conflicts: the generator lists disagreements between sources; only conflicts naming at least two retrieved sources
  are kept. The answer then states each position with its citation and a warning is added.
- Outdated documents: documents have `effective_date` and `status` (`active` or `superseded`), set at upload or with
  `PATCH /documents/{id}/metadata`. The prompt shows both for every source; superseded documents are ranked after
  active ones within the top K; citing a superseded document adds a warning.
- Prompt injection: source text and attribute values cannot close or fake a `<source>` block; the prompts state that
  sources are data. Model behaviour on injected text is measured by the `injection` questions of the answer evaluation.
- `EVIDENCE_CHECK` and `CLAIM_VERIFICATION` can be switched off; a question then costs fewer LLM calls
  (with everything on: rewrite, evidence check, answer, verification = 4 calls, plus up to 2 more on retries).

This file will be expanded phase by phase.

## PostgreSQL and security (Phase 8)

Tables: `users`, `departments`, `documents`, `document_access` (explicit grants), `conversations`, `messages`
(assistant messages keep the full answer as JSON), `feedback`, `audit_logs`. Roles are a column on `users`
(`admin` or `employee`). Schema changes go through Alembic migrations in `backend/migrations/`.

Upload flow: the request validates and stores the file and creates the `documents` row (`queued`); a background
task extracts, chunks, embeds and indexes it and sets `indexed` or `failed`.

Question flow: the logged-in user's readable document ids are read from PostgreSQL for every question and become
the Qdrant filter. Details are in `docs/security.md`.

## Deployment (Phase 10)

- `app.main:app` is the API alone (development with the Vite dev server, tests).
- `app.web:app` mounts that API under `/api` and serves the built React app for every other address, so
  one process serves the whole application. The React app reads the address itself (`/documents`, `/users`),
  which is why the API cannot share the root paths.
- The Docker image builds the React app, installs CPU-only PyTorch, downloads both models at build time and
  runs migrations on start. `docker compose --profile app` adds it next to PostgreSQL and Qdrant.
- Qdrant can also run in its local folder mode (`QDRANT_URL=qdrant_data`) and the database in SQLite, for a
  computer without Docker or a single container.
