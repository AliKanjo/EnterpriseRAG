# Evaluation

Planned test set (about 100 questions): 40 answerable, 25 unanswerable, 15 multi-document, 10 ambiguous, 10 conflicting.
Metrics: Recall@K, Precision@K, MRR/NDCG, faithfulness, answer relevancy, citation accuracy, abstention accuracy.

## Current set

`data/eval/questions.jsonl`: 27 questions over the 3 sample documents (18 answerable, 3 multi-document, 6 unanswerable).
Each answerable question names the document and section that should be retrieved.

Run (from `backend/`):

```bash
python -m app.evaluation.retrieval_eval
```

## Baseline (Phase 4, 2026-12-13)

Embedding model `BAAI/bge-small-en-v1.5`, top-5, chunk size 1000 / overlap 150, no reranking.

- Recall@1 1.00, Recall@5 1.00, MRR 1.00 (16 answerable questions).
- Lowest top score among answerable questions: 0.613 ("Can I take a vacation after working for six months?").
- Highest top score among unanswerable questions: 0.587 ("What is the parental leave policy?").

The gap between the two is small (0.026), so the similarity score alone is not a safe refusal rule.
The pipeline therefore uses a cautious pre-filter (`MIN_RETRIEVAL_SCORE=0.55`) that only blocks clearly
unrelated questions without calling the LLM; questions above it reach the LLM, which must return
`insufficient_evidence` or an answer with quotes that are verified against the sources.

These numbers come from a very small, easy set (three short documents, one section per answer) and will
fall as harder questions and documents are added. Answer quality has not been measured yet: that needs the
Groq key (Phase 4/7).


## Phase 6 comparison (2026-12-13)

Same 27 questions, top-5, run through the app's own retrieve and rerank steps (no LLM, so no query rewriting).

- Semantic only: Recall@1 1.00, Recall@5 1.00, full recall@5 (all sections of multi-document questions) 1.00, MRR 1.00.
- Hybrid (semantic + keyword, RRF): identical.
- Hybrid + cross-encoder reranking: identical.

So hybrid search and reranking show no measurable gain yet: the set is too easy (three short documents, few
competing passages), and every setup already finds the right section first. A harder set (longer documents,
similar sections across documents, exact codes and names) is needed to measure them; this is planned
as the eval set grows to about 100 questions.

### Reranker score is not used to refuse

With `cross-encoder/ms-marco-MiniLM-L-6-v2`, the relevance score (0 to 1) of the correct top passage was
near zero for several answerable questions: 0.000 for "When do I need a doctor's note for being ill?",
0.002 for "Will the company pay for wine at a business dinner?", 0.076 for "What do I do with a suspicious
email?". A refusal threshold of 0.5 on this score would have refused 7 of 21 answerable questions.
The model ranks well but its scores are not calibrated for this kind of text, so the reranker only orders the
evidence and the refuse-or-answer decision stays on semantic similarity (`MIN_RETRIEVAL_SCORE`).

### Not measured yet

LLM query rewriting (needs the Groq key) and answer quality.
