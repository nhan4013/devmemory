# DevMemory

Hybrid-retrieval memory for a developer's own material — **markdown notes, source code, git commits and stack traces** — with a debugging agent on top.

Not a "chat with your docs" toy: the interesting part is that these three data types need genuinely different handling (AST chunking for code, heading-aware chunking for prose, normalization for traces), and that every answer is measured — per-stage latency, tokens, cost, and an eval harness that scores the agent's diagnoses against hand-written criteria.

```
devmem ingest ~/notes            # markdown + .py files + git log
python -m worker.main --drain    # parse -> chunk -> embed
devmem search "SKIP LOCKED"      # full-text (fast, no model load)
devmem search "..." --hybrid     # + vector, fused with RRF
devmem ask "tại sao chọn k=60?"  # RAG answer with citations
devmem triage crash.txt          # find similar past errors + diagnose
devmem agent bug.txt             # ReAct agent, human-in-the-loop
```

---

## Architecture

### Ingestion — write path

```mermaid
flowchart TD
    CLI["devmem ingest / FastAPI"] -->|"same transaction"| PG[("PostgreSQL<br/>documents + jobs")]
    PG -->|"SELECT … FOR UPDATE SKIP LOCKED"| W[Ingestion worker]
    W --> SM{"state machine"}
    SM -->|markdown| MD["heading-aware chunker<br/>(code fences kept whole)"]
    SM -->|.py| AST["tree-sitter AST chunker<br/>(function/class kept whole)"]
    SM -->|git commit| DIFF["message + per-file diff"]
    MD & AST & DIFF --> EMB["bge-m3 embedding<br/>(1024-d)"]
    EMB --> CH[("chunks + tsvector/GIN")]
    EMB --> QD[("Qdrant<br/>point_id = chunk UUID")]
```

The job row is inserted in the **same transaction** as the document, so there is no dual-write drift between "data exists" and "work is queued". `FOR UPDATE SKIP LOCKED` lets several workers pull from the queue without blocking each other or deadlocking — no Kafka or Redis at this scale. A crash releases the row lock; a stale `running` job returns to `pending` after a five-minute visibility timeout. Re-ingesting the same content is a no-op via a `file_hash` UNIQUE constraint (for commits the SHA is already a content hash).

### Query — read path

```mermaid
flowchart LR
    Q["query"] --> P["asyncio.gather"]
    P --> V["Qdrant vector top-20"]
    P --> F["Postgres FTS top-20"]
    V & F --> RRF["RRF fusion<br/>score = Σ 1/(k+rank), k=60"]
    RRF --> RR["cross-encoder rerank<br/>bge-reranker-v2-m3"]
    RR --> TOP["top-5"]
    TOP --> LLM["LLM + citations"]
    LLM --> SSE["SSE stream"]
    LLM --> QL[("query_logs<br/>trace_id, latency, tokens, cost")]
```

Dense and lexical retrieval answer different questions — vector search finds "the paragraph that means this", full-text finds the literal `ERR_CONN_REFUSED` or variable name. Both run concurrently, are fused by rank (RRF needs no score normalization), then a cross-encoder re-scores the survivors, because scoring `[query; doc]` jointly is more accurate than comparing two independently-computed embeddings — and too slow to run on the whole corpus.

**Postgres stays the source of truth.** Vector hits are joined back by `chunk_id`, so a Qdrant point whose document was deleted simply drops out of the result set. That removes the need for two-way synchronization between the stores.

### Stack-trace triage

```mermaid
flowchart LR
    T["stack trace"] --> N["normalize<br/>strip line numbers,<br/>hex addresses, path prefixes"]
    N --> E["embed"]
    E --> S{"cosine ≥ 0.95<br/>vs known errors?"}
    S -->|yes| DUP["occurrences++<br/>(same bug recurring)"]
    S -->|no| NEW["insert error"]
    DUP & NEW --> CTX["similar errors + their past diagnoses<br/>+ related notes via hybrid search"]
    CTX --> D["LLM diagnosis with [E*] / [n] citations"]
    D --> R[("resolutions<br/>confirmed_by_human")]
```

Normalization is what makes two occurrences of one bug comparable: line numbers shift, addresses change, absolute paths differ per machine, but the exception type and the ordered call frames identify the bug. Verified on this project's own `GeneratedAlwaysError`: the same trace with different line numbers matched at similarity 1.00 and incremented `occurrences` instead of creating a duplicate.

---

## Data model

```
sources ──1:N── documents ──1:N── chunks     (chunk.id == Qdrant point_id)
errors  ──1:N── resolutions                  (confirmed_by_human gates writes)
jobs                                          (SKIP LOCKED queue)
query_logs                                    (trace_id, stage latencies, tokens, cost)
```

`chunks.content_tsv` is a Postgres **generated column** (`GENERATED ALWAYS AS (to_tsvector(...)) STORED`) with a GIN index, so the search vector can never drift from the content — no trigger, no application code. `jobs` has a partial index on `state='pending'` so the queue scan stays small as completed jobs accumulate.

---

## Stack

| Layer | Choice | Why |
|---|---|---|
| API | FastAPI + Pydantic v2 | async-native, fits SSE |
| Data | PostgreSQL 16, SQLAlchemy 2.0 async, asyncpg | metadata + full-text + job queue in one ACID store |
| Vector | Qdrant (self-hosted) | HNSW, strong filtering; `point_id = chunk UUID` keeps the stores aligned |
| Embedding | `bge-m3` (1024-d, ≤8192 tokens) | handles mixed Vietnamese/English notes and code |
| Reranker | `bge-reranker-v2-m3` (Apache-2.0) | self-hosted cross-encoder |
| Generation | OpenAI-compatible gateway | model swappable via `LLM_MODEL` |
| Agent | plain-Python ReAct loop | own the loop; no framework lock-in |
| Observability | `query_logs` + Sentry | per-request trace, stage latency, token cost |

---

## Results

Measured on this repository's own content — 38 documents, 182 chunks (92 code, 70 diff, 20 markdown).

**Query latency (warm, CPU-only):** retrieve 155 ms → rerank ~5 s → generate ~12 s. Rerank is CPU-bound; cutting `max_length` to 256 tokens and reranking the top 10 rather than 20 took it from 210 s to 5 s. A GPU or a hosted rerank API is the next step and the code path is unchanged.

**Error clustering** (144 records: LogHub BGL alerts + own errors): HDBSCAN finds 7 clusters, **DBCV 0.79**, noise 13%. The clusters line up almost 1:1 with the BGL alert labels despite being unsupervised. The XGBoost router reaches macro-F1 0.82 on cheap features (no embedding at inference). Full report with plots: [`reports/metrics.md`](reports/metrics.md).

Silhouette score is deliberately **not** used — it assumes convex clusters and is misleading for density-based clustering. DBCV plus noise fraction is the right pair.

**Agent evals** — 4 planted bugs, diagnosis and fix scored separately by an LLM judge:

| model | diagnosis | fix pass | completion | cost |
|---|---|---|---|---|
| DeepSeek-V3 | 1.00 | 3/4 | 4/4 | $0.011 |
| Claude Haiku 4.5 | 0.75 | 2/4 | 4/4 | $0.018 |

Scoring the two separately is the point: both models diagnose better than they fix. On the lock-TTL case each correctly identified that the lock expires mid-job, and each still missed that the unlock must be ownership-checked. A single blended score would have hidden that. Full dashboard: [`reports/evals.md`](reports/evals.md).

**The judge is itself validated.** `evals/calibrate.py` runs hand-labelled probes; a judge that disagrees with the labels is rejected before its scores are used. This caught a judge model marking a textbook TOCTOU diagnosis as FAIL — its scores would have been noise.

---

## Running it

```bash
docker compose up -d                 # Postgres 16 + Qdrant
uv pip install -e ".[ml]"            # add [analysis] for the clustering report
cp .env.example .env                 # set LLM_API_KEY
alembic upgrade head

devmem ingest ~/notes
python -m worker.main --drain        # or run without --drain to poll continuously
uvicorn app.main:app --reload        # /health, /query?q=... (SSE)
```

Tests and the eval gate:

```bash
pytest tests/ -q
python -m evals.calibrate            # judge must pass before its scores count
python -m evals.run                  # exits 1 if diagnosis quality regresses
python -m ml.error_analysis          # writes reports/metrics.md + plots
```

Architecture decisions and their trade-offs are recorded in [`docs/adr/`](docs/adr/).
