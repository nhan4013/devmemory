# ADR 0003 — Reranking within a CPU budget

**Status:** accepted · **Date:** 2026-07-27

## Context

A cross-encoder scores `[query; document]` jointly and is markedly more accurate than comparing two independently-computed embeddings — but it must run once per candidate, so it only fits over a shortlist.

The first working version reranked all 20 RRF candidates at the model's default sequence length. Measured cost: **210 seconds per query**. Unusable.

## Decision

Cap the cross-encoder at `max_length=256` tokens, truncate each candidate to 1000 characters for scoring only, and rerank the **top 10** RRF candidates rather than 20.

Benchmarked on this CPU before choosing: 1043 ms/pair at 512 tokens, 647 ms at 256, 426 ms at 128. 256 was the knee — half the cost of 512 while still covering the discriminative part of a chunk.

Truncation applies to *scoring* only. The full chunk text is what reaches the LLM prompt.

## Consequences

**Gained.** Rerank went from 210 s to ~5 s, making the pipeline usable end to end. The choice is grounded in a measurement on the actual hardware rather than a number copied from a blog post.

**Given up.** A relevant passage buried past the first 1000 characters of a long chunk can be under-scored. A candidate ranked 11–20 by RRF can no longer be rescued by the reranker.

**Vindicated by measurement, after the fact.** This ADR originally justified the
reranker on the general argument that a cross-encoder scores more accurately. The
golden set later put a number on it: re-ranking lifts recall@5 from 0.89 to 0.96
and repairs a regression that rank fusion introduced on code questions (0.71 to
1.00). It is the largest single improvement in the pipeline, which is what makes
five seconds defensible rather than merely tolerated. See `reports/retrieval.md`.

**The honest limitation:** ~5 s of rerank is still far from the 3 s end-to-end target set at the start. The remaining cost is CPU inference, not algorithm choice — a GPU or a hosted rerank API removes it with no code change beyond `ml/reranker.py`. Both knobs (`max_length`, pool size) are single constants, deliberately, so raising them after a hardware change is a one-line edit.
