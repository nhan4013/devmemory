# Retrieval quality on the golden set

28 questions · depth 20 per retriever · RRF k=60 · rerank pool 10

A question counts as answered when a retrieved chunk contains the expected substring. Chunk UUIDs are not used as keys — re-indexing a changed file mints new ones, so a UUID-keyed golden set would rot on the next commit.

## Overall

| config | recall@1 | recall@5 | MRR | misses |
|---|---|---|---|---|
| fts | 0.32 | 0.43 | 0.374 | 16 |
| vector | 0.46 | 0.89 | 0.635 | 3 |
| hybrid | 0.54 | 0.89 | 0.683 | 3 |
| hybrid+rerank | 0.54 | 0.96 | 0.702 | 1 |

## recall@5 by question type

| type | n | fts | vector | hybrid | hybrid+rerank |
|---|---|---|---|---|---|
| code | 7 | 0.57 | 0.86 | 0.71 | 1.00 |
| decision | 6 | 0.50 | 1.00 | 1.00 | 1.00 |
| lexical | 6 | 0.83 | 0.83 | 1.00 | 1.00 |
| semantic | 9 | 0.00 | 0.89 | 0.89 | 0.89 |

## RRF k sweep (hybrid, no rerank)

| k | recall@5 | MRR |
|---|---|---|
| 1 | 0.89 | 0.707 |
| 2 | 0.89 | 0.689 |
| 5 | 0.89 | 0.689 |
| 10 | 0.89 | 0.683 |
| 30 | 0.89 | 0.683 |
| 60 | 0.89 | 0.683 |
| 100 | 0.89 | 0.683 |

## Per question

| id | type | fts | vector | hybrid | hybrid+rerank |
|---|---|---|---|---|---|
| skip-locked | lexical | 1 | 1 | 1 | 1 |
| generated-tsvector | lexical | 1 | 1 | 1 | 1 |
| rrf-constant | lexical | 1 | — | 3 | 1 |
| partial-index-pending | lexical | 7 | 1 | 1 | 1 |
| bge-model-name | lexical | 2 | 1 | 1 | 1 |
| reranker-max-length | lexical | 1 | 1 | 1 | 1 |
| avoid-duplicate-work | semantic | — | 2 | 2 | 3 |
| same-crash-twice | semantic | — | 3 | 3 | 2 |
| merge-two-result-lists | semantic | — | 1 | 1 | 1 |
| keep-functions-whole | semantic | — | 4 | 4 | 2 |
| dont-reimport-unchanged | semantic | — | 8 | 8 | 9 |
| keep-credentials-out | semantic | — | 1 | 1 | 1 |
| remember-conclusions | semantic | — | 4 | 5 | 4 |
| cost-per-request | semantic | — | 2 | 2 | 1 |
| two-searches-at-once | semantic | — | 4 | 4 | 4 |
| rrf-fuse-fn | code | — | 7 | 7 | 5 |
| normalize-trace-fn | code | 1 | 3 | 1 | 3 |
| parse-python-fn | code | — | 1 | 2 | 2 |
| run-agent-fn | code | 2 | 3 | 1 | 3 |
| claim-job-sql | code | 1 | 2 | 1 | 1 |
| hybrid-search-fn | code | — | 4 | 6 | 3 |
| install-hook-fn | code | 1 | 1 | 1 | 1 |
| why-not-kafka | decision | 1 | 1 | 1 | 1 |
| why-two-stores | decision | — | 2 | 2 | 2 |
| rerank-budget-decision | decision | — | 1 | 1 | 1 |
| judge-calibration-decision | decision | 1 | 1 | 1 | 1 |
| commit-not-watcher | decision | — | 1 | 1 | 1 |
| no-agent-framework | decision | 3 | 2 | 3 | 2 |

Cells are the rank at which the expected content appeared; — means not found.
