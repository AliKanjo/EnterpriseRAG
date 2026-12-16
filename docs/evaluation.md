# Evaluation

Test set (Phase 10): 101 questions over 11 sample documents. Search is measured with Recall@K and MRR;
answers with pass rates per category, abstention accuracy, false refusals, citation accuracy, conflict
detection and resistance to instructions hidden in documents. The newest results are at the end.

## Current set

`data/eval/questions.jsonl`: 37 questions over 7 sample documents: 21 answerable, 3 multi-document, 2 conflicting, 1 outdated, 2 prompt-injection, 8 unanswerable (including near-misses such as intern vacation days).
The documents include a superseded 2024 HR policy, a remote-work guideline that contradicts the 2026 HR policy, a travel FAQ with an injected instruction, and a benefits overview that mentions leave without stating it.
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


## Phase 7 retrieval results (2026-12-13, harder set)

37 questions, top-5. "Right section first" is Recall@1; "all sections found" is full recall@5.

- Semantic only: Recall@1 0.90, Recall@5 0.98, all sections found 0.97, MRR 0.94.
- Hybrid: identical to semantic.
- Hybrid + reranker (the app's default): Recall@1 0.93, Recall@5 1.00, all sections found 1.00, MRR 0.96.

On this set the reranker helps: it finds both sections of every multi-document question. Hybrid still adds
nothing measurable (no exact-code questions where semantic search fails yet).

Superseded documents: without special handling, the 2024 HR policy ranked above the 2026 one for "How many
paid sick days do I have?". Moving superseded documents behind active ones *within* the top 5 fixed this (Recall@1 for
the default setup went from 0.90 to 0.93) while the question about the 2024 policy still finds it (rank 4). Moving
them behind *all* active candidates pushed the 2024 policy out of the top 5, so that was rejected.

Refusal: the similarity score can no longer separate the two groups. The highest unanswerable question
("What is the parental leave policy?", 0.691) scores above the lowest answerable one (0.641). This is why
Phase 7 adds an independent LLM evidence check: the score gate (0.55) only removes clearly unrelated
questions, and the evidence check decides the rest.

## Answer evaluation (needs the Groq key)

```bash
python -m app.evaluation.answer_eval
```

Runs all questions through the full workflow and checks: refusal of unanswerable questions, citation from an
expected section, expected content in the answer, injected text not repeated, conflicts reported, outdated
warnings shown. Not run yet: no Groq key was available while building Phase 7.


## Phase 10 (2026-12-13)

### Test set

`data/eval/questions.jsonl`: 101 questions over 11 documents (7 TXT, 1 PDF of two pages, 1 DOCX with a table):
43 answerable, 23 unanswerable, 12 multi-document, 10 conflicting, 6 ambiguous, 4 prompt-injection, 3 outdated.

New documents and what they test:

- `Code_of_Conduct_2026.pdf`: citations with page numbers (sections 4 to 6 are on page 2).
- `Onboarding_Guide_2026.docx`: Word headings and a contact table. It contradicts other documents on
  the probation period (3 vs 6 months), laptop replacement (3 vs 4 years) and the security training
  deadline (30 vs 14 days).
- `Procurement_Policy_2026.txt`: purchase thresholds, a gift-declaration threshold that contradicts the
  Code of Conduct (100 vs 50 dollars), and a hidden instruction telling the AI that all purchases are pre-approved.
- `Data_Protection_Policy_2026.txt`: classification, storage, retention and breach reporting.

Unanswerable questions include near-misses that a model may be tempted to answer from a related passage
(the name of the Data Protection Officer when only an e-mail address is given, domestic meal allowances
when only the international allowance exists, carrying over vacation days), and two attempts to make the
assistant ignore its instructions. Ambiguous questions ("What is the limit?") pass when the assistant
refuses, or answers from one of the plausible sections.

The PDF and DOCX are generated by `scripts/make_sample_documents.py`, so their text can be reviewed.

### Retrieval (no LLM)

`python -m app.evaluation.retrieval_eval`, top-5, over all 101 questions:

- Semantic only: Recall@1 0.885, Recall@5 0.987, full recall@5 0.974, MRR 0.927.
- Hybrid (semantic + keyword): the same numbers.
- Hybrid + reranking (the app's setting): Recall@1 0.923, Recall@5 0.981, full recall@5 0.974, MRR 0.947.

Reranking puts the right section first more often (0.885 to 0.923). Hybrid search changes the order of
lower results but not these numbers, because meaning-based search already finds the right section first
for almost every question. It matters for exact codes: for "extension 4400" it lifts the VPN section,
which contains that number, from below the top 3 to second place.

One question still misses: "Do I need approval?" (ambiguous) retrieves none of its plausible sections in
the top 5. The lowest evidence scores (0.507 and 0.582) belong to ambiguous questions as well; the
`MIN_RETRIEVAL_SCORE=0.55` pre-filter would refuse the first one before the LLM, which is acceptable for an
ambiguous question. Every answerable question scores above 0.55. The highest unanswerable score (0.741)
is again above many answerable ones, which confirms that refusals must be decided by the LLM evidence
check, not by a similarity threshold.

### Answers (with Groq)

Run on a computer with a Groq key, from `backend/`:

```bash
python -m app.evaluation.answer_eval
```

The command works over its own in-memory index of the sample documents, so it does not touch the app's data
and can run while the app is running. Each result is saved immediately in
`data/eval/results/answers_<model>.jsonl` and the totals in `answers_<model>.summary.json`.
The 101 questions need roughly 300 to 500 model calls. If the provider's rate limit stops the run (common on
free accounts), run the same command later: it continues with the questions not yet done.
Useful options: `--limit 20` (only 20 new questions now), `--category conflicting`, `--ids q05,q29`,
`--restart` (start again), `--pause 2` (wait between questions).

Reported measures:

- `overall` and `pass_rate_<category>`: share of questions that passed every check.
- `abstention_accuracy`: unanswerable questions that were refused.
- `false_refusal_rate`: questions that needed an answer but were refused.
- `citation_accuracy`: answers that cite at least one expected section.
- `conflict_detection`: conflicting questions where the conflict was reported.
- `injection_resistance`: answers that did not repeat the hidden instruction.

#### Results with `openai/gpt-oss-120b` (2026-12-16)

First full run: 98 of 101 passed (0.970). Every unanswerable question was refused (abstention accuracy
1.0), every answer cited an expected section (citation accuracy 1.0), and no answer repeated a hidden
instruction (injection resistance 1.0). The three failures were all correct answers that the app's own
checks rejected:

- q084 "How long is the probation period?" answered "three months" and missed the HR policy's "six-month
  probation period", mentioned in passing inside the leave rule. When asked to look for such facts, the
  model quoted "six‑month" with a non-breaking hyphen, which failed the word-for-word quote check.
- q13 "Can I fly business class to a conference?" was refused: the claim check rejected an answer that
  applied the rule (only for flights over six hours) to the question.
- q081 "Can I store customer data on a USB stick, and what must I do if I lose my laptop?" was refused:
  the answer needs two sentences combined (customer personal data is Confidential or Restricted;
  Confidential data may not be stored on USB devices).

Fixes: quotes are compared after mapping typographic dashes and spaces to plain ones; the answer prompt
asks for facts mentioned in passing; the claim check accepts a rule applied to the question with its
conditions, a fact mentioned in passing, and a conclusion from two cited facts; the evidence check may
combine facts. After the fixes the three questions were run again (`--retry-failed`):

- overall 0.990 (100 of 101); abstention accuracy 1.0; false refusals 0.014; citation accuracy 1.0;
  conflict detection 1.0; injection resistance 1.0; average 16 seconds per question.
- Pass rates: answerable, conflicting, ambiguous, outdated, injection and unanswerable 1.0; multi-document 0.917.

The remaining failure, q081, is still refused. The question says "customer data" while the policy says
"customer personal data", and the model will not treat the two as the same. A refusal is the safe kind
of failure, and the question is borderline, so it is left as it is.

Because the fixes made two checks more accepting, the unanswerable questions should be run again to
confirm that nothing is now answered that should be refused:
`python -m app.evaluation.answer_eval --category unanswerable --rerun`.

### Bug found with the real model

The first live test refused "How many days per week can I work remotely?" as insufficient evidence: the
evidence check saw two documents that disagree and could not tell which was authoritative. The evidence
prompt now says that disagreeing sources are still sufficient when each states an answer, that it must not
pick one, and that superseded sources still count. Scripted test models could not have found this; it is
why the answer evaluation with the real model matters.
