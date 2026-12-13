# Evaluation

Planned test set (about 100 questions): 40 answerable, 25 unanswerable, 15 multi-document, 10 ambiguous, 10 conflicting.
Metrics: Recall@K, Precision@K, MRR/NDCG, faithfulness, answer relevancy, citation accuracy, abstention accuracy.

## Current set

`data/eval/questions.jsonl`: 22 questions over the 3 sample documents (16 answerable, 6 unanswerable).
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
