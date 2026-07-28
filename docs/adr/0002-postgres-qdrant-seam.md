# ADR 0002 — Two stores, one source of truth

**Status:** accepted · **Date:** 2026-07-27

## Context

Hybrid retrieval needs dense vectors and a lexical index. Both can live in one store — pgvector inside Postgres, or Qdrant's own sparse-vector support since 1.7 with server-side RRF fusion since 1.10. Splitting them creates a seam: two systems that can disagree about what exists.

## Decision

Keep metadata, chunk text and the full-text index in Postgres; keep dense vectors in Qdrant. Use the **chunk UUID as the Qdrant point id**, and treat **Postgres as the source of truth**.

Every retrieval path returns chunk ids from Qdrant and then joins them back to Postgres for the content. A point whose document was deleted simply fails the join and drops out of the results.

## Consequences

**Gained.** Deletion needs no distributed transaction — dropping the Postgres row is enough to make the vector unreachable, and Qdrant cleanup is best-effort garbage collection rather than a correctness requirement. Retrieval never serves content that no longer exists. Each engine is used for what it is good at, and RRF fusion is written explicitly in application code, so the ranking is inspectable and tunable.

**Given up.** Two services to run instead of one. Orphaned points accumulate in Qdrant until cleaned. A vector search that returns mostly stale ids yields fewer than `n` results — mitigated by over-fetching before the join, at the cost of a slightly larger fetch.

**The alternative that nearly won:** pgvector. It removes the seam entirely and would have been the right call for a corpus of this size. Qdrant was chosen for the operational experience of managing the seam explicitly and for the headroom (quantization, payload filtering, sparse vectors) if the corpus grows. This is a deliberate trade, not an oversight.
