# ADR 0006 — A commit is the learning signal, not a file save

**Status:** accepted · **Date:** 2026-07-28

## Context

Until now a developer had to run `devmem ingest` by hand, so in practice the index went stale. The obvious fix is a filesystem watcher: index every file the moment it changes.

There is also a second, larger question hiding behind the first one. Indexing more material makes retrieval *broader*; it does not make the system *learn*. A tool that has read every version of every file still re-derives the same conclusion every time it is asked.

## Decision

**Trigger on commits, via a `post-commit` hook — no watcher.** `devmem init` indexes the repo once and installs the hook; from then on every commit calls `devmem sync`, which diffs against the last synced commit rather than rescanning.

**Separate learning from indexing.** A `lessons` table holds short, general rules ("a lock TTL must outlast the job, and the unlock must verify ownership"). After a debugging session the agent proposes one; it is stored only if the developer confirms it, and confirmed lessons are injected into later answers, triage runs and agent prompts.

## Consequences

**Why commits and not file saves.** Every Ctrl-S would mean re-embedding half-written code — CPU on every keystroke burst, and an index full of transient broken states. A commit is the developer explicitly saying "this state means something", so it is both the cheaper trigger and the better signal. The cost is latency: work stays unindexed until it is committed. For a memory of *decisions* that is the right trade; for live editor assistance it would not be.

**Safe by default on secrets.** Automatic ingestion turns a leaked credential into a permanent, searchable record, so in a git repo only **tracked** files are considered — which inherits `.gitignore` for free. A name deny-list and a narrow content scan catch a committed `.env` or a key pasted into a fixture. This had to be in the first version, not added later: an index is much easier to poison than to clean.

**The hook is honest about its scope.** If git is configured with a hooks directory outside the repo (a global `core.hooksPath`), installing there would silently affect every repository on the machine. That is the developer's decision, so it requires `--allow-shared-hooks`. The hook also embeds the absolute path of the `devmem` that installed it — with a bare `devmem`, a venv install produces a hook that is a silent no-op, which is worse than no hook at all because it looks installed.

**Lessons are gated and revocable.** Nothing is stored without confirmation, and the confirmation prompt fails closed when stdin is not a terminal — a scripted run must not be able to approve on the developer's behalf. Lessons are superseded rather than edited, so a wrong one can be traced and retired. `times_used` is counted on every application, which is the beginning of an answer to "is this lesson actually helping".

**What is honestly not solved.** `times_used` shows a lesson is being *applied*, not that it *helps*. Demonstrating that needs a golden set: the same questions answered with and without lessons injected, recall and answer quality compared. Until that exists, the lessons loop is a plausible mechanism with a human gate — not a measured improvement. That is the next piece of work, and it is a measurement problem, not a feature.

**Given up.** No live-editing awareness. No ingestion of pull-request discussion or CI logs, both of which carry real knowledge and neither of which is a commit. A lesson learned in one repo applies globally unless scoped, which is convenient and occasionally wrong.
