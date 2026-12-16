---
title: Enterprise RAG
emoji: 📚
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 8000
pinned: false
short_description: Company knowledge assistant that cites every claim
---

# Enterprise RAG: company knowledge assistant (demo)

Answers questions from company documents, cites a source for every claim, refuses when the
documents do not hold the answer, and reports when two documents disagree. Each user sees only
the documents their role and department allow.

This demo holds 11 fictional sample documents. Use the demo login shown on the sign-in page:
it is an employee of the HR department, so some Finance documents are hidden from it.
The demo starts fresh after every restart.

Source code, evaluation results and documentation: https://github.com/AliKanjo/EnterpriseRAG
