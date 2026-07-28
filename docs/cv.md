# CV bullets

Every number below is measured and reproducible from this repository — see `reports/` and `docs/adr/`.

## Full version (portfolio / cover letter)

> **DevMemory — hybrid retrieval and debugging agent over developer material** · Python, FastAPI, PostgreSQL, Qdrant, bge-m3
>
> - Built a production-style hybrid RAG pipeline over the three hardest developer data types — source code (tree-sitter AST chunking), markdown, and stack traces — with concurrent dense + lexical retrieval fused by Reciprocal Rank Fusion, then re-scored by a `bge-reranker-v2-m3` cross-encoder before generation with inline citations, streamed over SSE.
> - Built a 28-question golden set to measure retrieval rather than assert it — recall@5 0.43 keyword-only, 0.89 dense, 0.96 with cross-encoder re-ranking — and reported the results that contradicted the original design story: rank fusion improves ordering but not coverage, and the canonical RRF constant is inert on this corpus.
> - Engineered an idempotent ingestion worker on a Postgres-backed job queue (`FOR UPDATE SKIP LOCKED`, jobs enqueued in the same transaction as the data to eliminate dual-write drift), and instrumented per-request observability: trace id, per-stage latency, token counts and cost, persisted to `query_logs`.
> - Implemented stack-trace normalization and similarity retrieval as a first-class feature: traces are stripped of line numbers, addresses and path prefixes so recurring bugs deduplicate instead of accumulating — verified at similarity 1.00 on the project's own recurring error.
> - Shipped a classical-ML layer clustering 144 errors with HDBSCAN validated by **DBCV 0.79** (deliberately not silhouette, which assumes convex clusters), plus an XGBoost router at macro-F1 0.82 on inference-cheap features with SHAP explanations and imbalance-aware precision-recall reporting.
> - Designed a plain-Python ReAct debugging agent (tools, step and time guardrails, human-in-the-loop before any write) and a CI eval harness that scores **diagnosis and fix separately** across models on planted bugs — surfacing that both evaluated models diagnose better than they repair — with the LLM judge itself validated against hand-labelled probes after an uncalibrated judge was caught rejecting a correct answer.

## Condensed (three lines, resume-length)

> - Hybrid RAG over code, markdown and stack traces: AST/tree-sitter chunking, concurrent dense + lexical retrieval, RRF fusion, cross-encoder reranking, cited answers over SSE — with per-stage latency, token and cost tracing on every request.
> - Idempotent ingestion on a Postgres `SKIP LOCKED` job queue (no Kafka at this scale); stack-trace normalization that deduplicates recurring bugs; HDBSCAN error clustering validated by DBCV 0.79 and an XGBoost router at macro-F1 0.82 with SHAP.
> - Plain-Python ReAct agent with human-in-the-loop, plus a CI eval gate scoring diagnosis and fix separately across models — including calibration probes that validate the LLM judge before its scores are trusted.

## One-liner

> Hybrid retrieval and debugging agent over a developer's own notes, code, commits and stack traces — AST chunking, RRF + cross-encoder reranking, HDBSCAN error clustering, and a CI eval harness with a calibrated LLM judge.

---

## Interview topics this project answers first-hand

| Topic | What to point at |
|---|---|
| End-to-end RAG design | `app/pipeline.py`; README query diagram |
| How do you know retrieval works? | `evals/golden_set.yaml`, `evals/retrieval.py`, `reports/retrieval.md` — per-config recall@k and MRR |
| Dense vs sparse, why hybrid, RRF `k` | `app/search.py` (RRF written by hand); ADR 0002 |
| Bi- vs cross-encoder, rerank budget | ADR 0003 — measured 647 ms/pair, 210 s → 5 s |
| Chunking heterogeneous data | `worker/code_chunker.py`, `worker/parsers.py`, `ml/traces.py` |
| Retrieval failure vs generation failure | `query_logs` + logged per-trace sources |
| Queue, idempotency, dual-write | ADR 0001; `file_hash` UNIQUE; state machine |
| Class imbalance, cluster validation | `reports/metrics.md` — DBCV, PR curves, SHAP |
| Agents: ReAct, tool design, HITL | `agent/react.py`; ADR 0004 |
| LLM-as-judge bias, eval design | ADR 0005; `evals/calibrate.py` |
| Hardest architectural decision | ADR 0002 — the two-store seam, and why pgvector nearly won |
