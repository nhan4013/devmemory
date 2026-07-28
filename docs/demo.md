# 5-minute demo script

Pre-flight: `docker compose up -d`, corpus already ingested, one uvicorn running, one terminal ready.
The reranker and embedder load lazily — **run one warm-up query before the demo** or the first command pays a 60-second model load.

---

### 0:00 — 0:30 · What it is

> DevMemory indexes my own material — notes, source code, git commits, stack traces — and answers questions over it with citations. The interesting part isn't the chat box; it's that those four data types need different handling, and that every answer is measured.

Show the repo tree briefly: `app/ worker/ ml/ agent/ evals/`.

---

### 0:30 — 1:30 · Ingestion and the queue

```bash
devmem ingest ~/projects/some-repo
python -m worker.main --drain
```

> The document row and its job row are inserted in one transaction, so "data exists but was never queued" can't happen. Workers claim jobs with `FOR UPDATE SKIP LOCKED` — they skip each other's rows instead of blocking, so no deadlock and no Kafka.

While it runs, show the state machine in `worker/main.py` and the partial index on pending jobs.

```sql
SELECT chunk_type, count(*) FROM chunks GROUP BY 1;
```

> Code was chunked by tree-sitter — one chunk per function or class, imports prepended as scope. Markdown by heading, with code fences kept whole. Commits into message plus per-file diff.

---

### 1:30 — 2:30 · Hybrid retrieval and why it exists

```bash
devmem search "combine multiple ranked lists"          # full-text: no results
devmem search "combine multiple ranked lists" --hybrid # vector finds the RRF section
```

> Full-text finds nothing — the notes never use that phrasing. Vector search finds it by meaning. The reverse is also true: for an error code or a variable name, lexical wins. That's why both run, concurrently, fused by rank with RRF — which needs no score normalization because it only uses positions.

Then show `reports/retrieval.md` so it isn't just this one query:

> 28 questions with known answers. Keyword-only gets recall@5 0.43 and misses **all nine** questions phrased in words the corpus doesn't use. Adding the reranker takes it to 0.96. And an honest one: merging the two searches doesn't improve coverage — both sit at 0.89 — it improves *ordering*, and it wins on questions where the wording is verbatim. I had claimed more than that before I measured it.

Then the full pipeline:

```bash
devmem ask "tại sao chọn k=60 cho RRF?"
```

> Answer streams over SSE with numbered citations, and the last line is the trace: retrieve 155 ms, rerank ~5 s, generate ~12 s, tokens in and out, cost. Every request writes a row to `query_logs`, so I can tell whether a bad answer was a retrieval failure or a generation failure.

---

### 2:30 — 3:30 · Stack-trace triage (the centrepiece)

```bash
devmem triage docs/sample_trace.txt
```

> This is the real trace from this project (`docs/sample_trace.txt`) — a generated-column insert error I actually hit in week two.

Then paste the **same bug with different line numbers**:

```bash
sed 's/line 88/line 92/' docs/sample_trace.txt | devmem triage -
```

> Similarity 1.00, same error id, `occurrences` goes to 2. Normalization strips line numbers, hex addresses and path prefixes and keeps the exception type plus ordered frames — so two occurrences of one bug collapse instead of accumulating as duplicates. That's the JetBrains/TraceSim deduplication idea applied to my own errors.

---

### 3:30 — 4:15 · Clustering and routing

Open `reports/metrics.md`.

> 144 errors, HDBSCAN finds 7 clusters, DBCV 0.79, 13% noise. The clusters line up almost one-to-one with the public dataset's alert labels, and nothing was supervised.
>
> DBCV, not silhouette — silhouette assumes convex clusters and gives a misleading number for density-based clustering. The XGBoost router hits macro-F1 0.82 on cheap features so routing a new error needs no embedding. SHAP shows which features drive it.

Point at the honest bit: one cluster has F1 = 0 because the cheap features can't split two sub-clusters the embeddings separate.

---

### 4:15 — 5:00 · Agent and evals

Open `reports/evals.md`.

> The agent is a ~50-line ReAct loop — no framework — with two tools plus a mandatory finish, capped at eight steps. It proposes; nothing is written to the database until I confirm.
>
> The harness scores diagnosis and fix **separately**. Both models diagnose the lock-TTL bug correctly and both still get the fix wrong — they miss that the unlock must be ownership-checked. One blended score would have hidden that.
>
> And the judge itself is under test: `evals/calibrate.py` runs hand-labelled probes. That caught a judge marking a correct TOCTOU diagnosis as FAIL — those scores would have been noise. It runs in CI as a regression gate.

**Close:** the architecture decisions and their trade-offs are in `docs/adr/` — including the one I'd reconsider (pgvector instead of two stores).

---

## Likely questions

| Question | One-line answer |
|---|---|
| Why not pgvector? | Would have been reasonable at this size — ADR 0002 records the trade honestly. Two stores means managing a seam; the chunk UUID as point id plus Postgres-as-truth is how I manage it. |
| Retrieval failure or generation failure? | `query_logs` separates them: the sources are logged per trace, so I can see whether the right chunk was retrieved and then ignored. |
| Why k=60? | It's Cormack et al.'s constant, and I measured whether it matters here: recall is identical for k from 1 to 100 and MRR moves by 0.024, best at k=1. So it's nearly inert on this corpus — I kept the default and wrote down the measurement instead of tuning noise. |
| Is 5 s rerank acceptable? | It's the price of the biggest quality win I have: recall@5 0.89 to 0.96, and it fixes fusion's regression on code questions. Still CPU-bound at 647 ms/pair, so a GPU or hosted rerank API removes the cost without touching the pipeline — ADR 0003. |
| Why does the fix pass rate lag diagnosis? | That's the finding, not a defect in the harness — understanding a bug and repairing it are different capabilities, which is exactly why they're scored apart. |
