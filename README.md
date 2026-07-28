<div align="center">

# 🧠 DevMemory

**Your own developer memory — searchable, and able to answer questions.**

Point it at your notes, your code, your git history and your crash logs.
Ask questions in plain language. Get answers with sources.

[![CI](https://github.com/nhan4013/devmemory/actions/workflows/ci.yml/badge.svg)](https://github.com/nhan4013/devmemory/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/)
[![Code style: ruff](https://img.shields.io/badge/lint-ruff-261230.svg)](https://github.com/astral-sh/ruff)

[What it does](#-what-it-does) · [Quick start](#-quick-start) · [How it works](#-how-it-works) · [Results](#-results) · [Design decisions](#-design-decisions)

</div>

---

## 💡 The problem

You solved this bug before. You wrote a note about that config flag. You made this exact decision three months ago and wrote down why.

Finding any of it again means grepping across notes, scrolling git log, and searching a chat history you can't quite remember the wording of. Plain keyword search only helps when you remember the exact words — and you usually don't.

**DevMemory indexes your own material and answers questions about it.** Not a general-purpose chatbot: it only answers from things *you* wrote, and it always shows which file the answer came from.

## ✨ What it does

| | |
|---|---|
| 🔍 **Search that understands meaning** | Ask "how do I avoid two workers doing the same job" and it finds your note about database locks — even though those exact words appear nowhere in it. |
| 💬 **Answers with sources** | Every answer is streamed live and numbered `[1]`, `[2]` back to the exact file it came from, so you can check it. |
| 🐛 **Crash-log triage** | Paste a stack trace. It tells you whether you've hit this bug before, how many times, what you concluded last time — and proposes a diagnosis. |
| 🧩 **Understands code as code** | A Python file is split by function and class, not chopped every 500 characters — so a retrieved snippet is always something complete you can read. |
| 🔄 **Keeps up with the repo on its own** | One `devmem init` and every future commit is indexed automatically. You never write a note or run an import — your commits *are* the input. |
| 🎓 **Remembers conclusions, not just text** | After a debugging session it proposes a durable rule ("a lock TTL must outlast the job, and unlock must check ownership"). You approve it, and it informs every later answer. |
| 📊 **Groups your errors automatically** | Clusters past errors into families without being told what the families are, then routes new ones into the right family. |
| 📈 **Measures itself** | Every request records how long each stage took, how many tokens it used, and what it cost. Nothing is guessed. |

## 🚀 Quick start

**You'll need:** [Docker](https://docs.docker.com/get-docker/), Python 3.12, and an API key for any OpenAI-compatible LLM endpoint.

```bash
# 1 — start the two databases (they run in Docker, nothing installed on your machine)
docker compose up -d

# 2 — install
uv pip install -e ".[ml]"          # add ".[analysis]" too if you want the error-clustering report

# 3 — configure: copy the example and put your LLM key in it
cp .env.example .env

# 4 — create the database tables
alembic upgrade head
```

Now point it at a project. **One command, then it keeps itself up to date:**

```bash
cd ~/my-project
devmem init                       # indexes the repo and installs a post-commit hook
```

From then on every commit is indexed automatically — you never run an import command again. Ask it something:

```bash
python -m worker.main --drain     # process the queue (run it once, or leave it polling)
devmem ask "why did I pick k=60?"
```

> **First run is slow.** The language models download once (~2.5 GB) and load into memory on first use. After that it's fast.

### Why a commit, and not every file save?

Indexing on every save means re-reading half-written code hundreds of times a day — expensive, and it fills the index with broken intermediate states. A commit is you saying *"this state means something"*. So DevMemory listens for commits: cheaper, and better material. Trade-off: work isn't searchable until you commit it.

**Your secrets stay out.** In a git repo only *tracked* files are considered, so anything in `.gitignore` is invisible by construction. On top of that, files whose name or content looks like a credential are refused even if committed.

### The commands

```bash
devmem init                          # set up a repo: index it + auto-index every future commit
devmem sync                          # index what changed (what the hook runs for you)
devmem search "exact words"          # fast keyword search, no AI needed
devmem search "a vague idea" --hybrid   # meaning-based + keyword search combined
devmem ask "a question"              # full answer with sources
devmem triage crash.log              # diagnose a stack trace
devmem agent bug-report.txt          # agent investigates, then you approve or reject
devmem lessons list                  # what it has learned and how often each was used
```

There's also an HTTP API — `uvicorn app.main:app` then `GET /query?q=...` streams the same answers.

## 🔧 How it works

### In plain language

Two things happen. **When you add material**, DevMemory splits it into readable pieces (a whole function, a whole section of a note, one commit), and stores each piece twice: once as text you can keyword-search, once as a list of numbers that captures its *meaning*.

**When you ask a question**, it searches both ways at the same time — meaning and keywords — merges the two result lists, has a second, more careful model re-read the top candidates and re-rank them, and hands the best five to an LLM to write the answer. The answer cites its sources so you can verify it.

Why both kinds of search? They fail in opposite ways. Meaning-based search finds "the paragraph that's about this" but is weaker on exact strings like `ERR_CONN_REFUSED`; keyword search is the reverse. Measured, the benefit of running both turned out to be **better ordering rather than broader coverage** — see [Results](#-results), where that expectation is corrected with numbers.

### Adding material

```mermaid
flowchart TD
    CLI["devmem init / sync<br/>(a git hook, after a commit)"] -->|"one transaction"| PG[("PostgreSQL<br/>documents + job queue")]
    PG -->|"workers claim jobs<br/>without blocking each other"| W[Worker]
    W --> SM{"what kind of file?"}
    SM -->|"note"| MD["split by heading<br/>(code blocks kept whole)"]
    SM -->|"Python"| AST["split by function/class<br/>(tree-sitter)"]
    SM -->|"git commit"| DIFF["message + one piece per file"]
    MD & AST & DIFF --> EMB["turn text into meaning-vectors"]
    EMB --> CH[("searchable text<br/>+ keyword index")]
    EMB --> QD[("Qdrant<br/>vector database")]
```

The document and its "please process this" job are saved together in one database transaction, so a file can never end up saved-but-never-indexed. Re-indexing the same content is free — it's recognised by content hash and skipped — and after the first run only what the commit touched is looked at.

### Answering a question

```mermaid
flowchart LR
    Q["your question"] --> P["both searches, at once"]
    P --> V["meaning search<br/>top 20"]
    P --> F["keyword search<br/>top 20"]
    V & F --> RRF["merge the two rankings"]
    RRF --> RR["re-read and re-rank<br/>the best candidates"]
    RR --> TOP["best 5"]
    TOP --> LLM["write the answer<br/>+ cite sources"]
    LLM --> SSE["stream it back"]
    LLM --> QL[("log timing,<br/>tokens, cost")]
```

### Triaging a crash

```mermaid
flowchart LR
    T["stack trace"] --> N["strip what changes<br/>between runs<br/>(line numbers, addresses)"]
    N --> S{"seen this<br/>before?"}
    S -->|yes| DUP["count it again<br/>— same bug"]
    S -->|no| NEW["record a new bug"]
    DUP & NEW --> CTX["past diagnoses<br/>+ related notes"]
    CTX --> D["propose a diagnosis"]
```

The trick is stripping out everything that differs between two occurrences of *the same* bug — line numbers shift when you edit a file, memory addresses change every run, file paths differ per machine — while keeping what identifies it. Tested on this project's own recurring bug: the same crash with different line numbers was recognised as one bug, not two.

## 📊 Results

Measured on this repository's own content: **79 documents → 396 pieces** (176 from code, 139 from commits, 81 from notes).

### Does the search actually work?

28 hand-written questions with a known correct answer, every configuration answering the same set. A question counts as answered when the retrieved text contains the expected content.

| config | recall@1 | recall@5 | MRR |
|---|---|---|---|
| keyword only | 0.32 | 0.43 | 0.374 |
| meaning only | 0.46 | 0.89 | 0.635 |
| both, merged | 0.54 | 0.89 | 0.683 |
| **both + re-ranking** | 0.54 | **0.96** | **0.702** |

Three things this measurement changed, including two that went against expectation:

- **Keyword search alone is not viable** — and the failure is total, not partial: on the 9 questions phrased in words the corpus never uses, it found the answer **0 times out of 9**.
- **Merging the two searches does *not* improve coverage.** Both "meaning only" and "both, merged" sit at 0.89. Merging improves *ordering* — the right answer moves up (recall@1 0.46 → 0.54) — and it clearly wins on questions where the wording is in the corpus verbatim (1.00 vs 0.83 for either search alone). The earlier claim that merging finds more was based on two hand-picked queries; it doesn't hold.
- **Re-ranking is the single biggest win**, and it earns its cost: 0.89 → 0.96, and it repairs a regression merging introduced on code questions (0.71 → 1.00).

The classic RRF constant `k=60` turned out to be **nearly irrelevant here**: recall is identical for every value from 1 to 100, and MRR varies by 0.024 — with the best value being `k=1`, the opposite of the usual argument for 60. With 28 questions that difference isn't significant, so the default stays; the point is that it was measured rather than assumed. → [full report](reports/retrieval.md)

**Speed** (warm, CPU only): search **155 ms** → re-ranking **~5 s** → writing the answer **~12 s**.
Re-ranking is the slow part and it's CPU-bound. Measuring it properly took it from 210 s down to 5 s; a GPU would remove the rest — and the table above is why it's worth paying for. See [ADR 0003](docs/adr/0003-rerank-budget.md).

**Error grouping** — 144 errors (this project's own plus a public dataset): found **7 groups**, quality score **DBCV 0.79**, 13% left as noise. The groups matched the public dataset's own labels almost exactly, without ever being shown them. The classifier that routes new errors scores **F1 0.82**. → [full report with charts](reports/metrics.md)

<div align="center"><img src="reports/cluster_map.png" alt="Error clusters" width="480"></div>

**Can the agent actually debug?** Four bugs were planted in this repo on purpose. An agent investigates each one with tools, then a separate "judge" model grades its answer against criteria written by hand — grading the *diagnosis* and the *fix* separately.

| Model | Understood the bug | Fixed it correctly | Finished | Cost |
|---|---|---|---|---|
| DeepSeek-V3 | 4/4 | 3/4 | 4/4 | $0.011 |
| Claude Haiku 4.5 | 3/4 | 2/4 | 4/4 | $0.018 |

Grading the two separately is the point: **both models understood the bugs better than they fixed them.** On one bug each correctly spotted that a lock expires too early, and each still missed that releasing the lock needs an ownership check. A single combined score would have hidden that. → [full dashboard](reports/evals.md)

And the judge is itself tested. It grades hand-labelled answers first; a judge that disagrees with the labels is rejected before its scores count. That caught a judge model marking a textbook-correct answer as wrong — its scores would have been noise. See [ADR 0005](docs/adr/0005-judge-calibration.md).

## 🛠 Built with

| | |
|---|---|
| **API & CLI** | FastAPI, Pydantic v2, server-sent events for streaming |
| **Storage** | PostgreSQL 16 (records, keyword search, job queue), Qdrant (meaning-vectors) |
| **Models** | `bge-m3` for meaning-vectors, `bge-reranker-v2-m3` for re-ranking, any OpenAI-compatible endpoint for writing answers |
| **Code parsing** | tree-sitter |
| **Machine learning** | HDBSCAN, XGBoost, SHAP, scikit-learn |
| **Quality** | pytest, ruff, GitHub Actions, Sentry, plus a custom eval harness |

Notably **not** used: Kafka or Redis for the job queue (PostgreSQL row locks handle it at this scale), and no agent framework (the agent loop is ~50 lines of plain Python). Both choices are written up in the ADRs below.

## 📐 Design decisions

Each one records what was gained, what was given up, and when it stops being the right call.

| | Decision |
|---|---|
| [0001](docs/adr/0001-postgres-job-queue.md) | PostgreSQL as the job queue instead of Kafka or Redis |
| [0002](docs/adr/0002-postgres-qdrant-seam.md) | Two databases, one source of truth — and why a single database nearly won |
| [0003](docs/adr/0003-rerank-budget.md) | Making re-ranking fit a CPU budget: 210 s → 5 s |
| [0004](docs/adr/0004-plain-react-loop.md) | A hand-written agent loop instead of a framework |
| [0005](docs/adr/0005-judge-calibration.md) | Don't trust an AI judge until you've tested the judge |
| [0006](docs/adr/0006-commit-driven-learning.md) | A commit is the learning signal, not a file save — and indexing isn't learning |

## 🧪 Development

```bash
pytest tests/ -q               # unit tests
python -m evals.retrieval      # measure search quality on the golden set
python -m evals.calibrate      # check the judge is trustworthy
python -m evals.run            # grade the agent; fails if quality drops
python -m ml.error_analysis    # regenerate the clustering report and charts
```

CI runs linting, formatting and tests on every pull request. If an `LLM_API_KEY` secret is set, it also runs the agent evaluation as a quality gate — a drop in diagnosis quality fails the build.

## 📁 Layout

```
cli/       the devmem commands, including init and incremental sync
app/       API, retrieval, answer pipeline, crash triage
worker/    ingestion worker, file-type splitters, and what is safe to index
ml/        embeddings, re-ranker, trace normalisation, error clustering
agent/     the ReAct agent loop and the lessons it learns
evals/     planted bugs, test cases, grading harness
docs/      design decisions, demo script
reports/   generated metrics and charts
```

---

<div align="center">

Built as a hands-on study of production retrieval systems — see [`docs/demo.md`](docs/demo.md) for a five-minute walkthrough.

</div>
