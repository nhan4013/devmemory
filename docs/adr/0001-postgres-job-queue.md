# ADR 0001 — Postgres as the job queue, not Kafka or Redis

**Status:** accepted · **Date:** 2026-07-27

## Context

Ingestion is asynchronous: a document is registered, then parsed, chunked and embedded by a worker. That needs a queue. The reflex choice is Kafka or a Redis-backed worker (Celery/RQ).

Two properties matter more than throughput here. First, the queue entry and the data it refers to must not diverge — if the document row commits but the enqueue fails, the document is silently never indexed. Second, this is a single-developer corpus: tens of thousands of chunks, a handful of workers.

## Decision

Use a `jobs` table in the same Postgres database, claimed with `SELECT ... FOR UPDATE SKIP LOCKED`.

The claim statement locks the chosen row and *skips* rows other workers hold, rather than waiting on them — so N workers pull disjoint jobs with no coordination and no deadlock. A partial index on `state = 'pending'` keeps the scan small as completed rows accumulate. `pgqueuer` uses the same pattern.

## Consequences

**Gained.** The enqueue happens in the same transaction as the document insert, so dual-write drift is structurally impossible. A crashed worker releases its row lock automatically, and any job left `running` past a five-minute visibility timeout returns to `pending`. One less service to run, back up and monitor.

**Given up.** Throughput ceiling is Postgres's, not Kafka's. No consumer groups, no replay, no fan-out to multiple independent consumers. Polling costs a query per interval where Kafka would push (`LISTEN`/`NOTIFY` would fix that if it mattered).

**When this stops being right:** sustained job rates in the thousands per second, multiple independent consumer groups over the same stream, or a need to replay history. None apply at this scale, and the state machine and worker interface are unchanged if the backing store is swapped.
