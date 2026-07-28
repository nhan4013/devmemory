# ADR 0004 — A plain-Python ReAct loop instead of an agent framework

**Status:** accepted · **Date:** 2026-07-27

## Context

The debugging agent does one thing: read a bug report, use two or three tools, and finish with a diagnosis and a fix. LangGraph, LangChain agents and similar frameworks all cover this case.

## Decision

Write the loop by hand — about fifty lines in `agent/react.py`. The model emits a Thought plus one JSON action per turn; the loop dispatches the tool and feeds the observation back as a user turn. Guardrails are explicit constants: `MAX_STEPS = 8`, a 180-second deadline, and a mandatory `finish` action.

## Consequences

**Gained.** Debugging is reading straight-line Python instead of stepping through framework internals. The transcript is a plain list, so the eval harness can inspect any turn. No dependency to keep current, no version pinning against a framework's release cadence.

The concrete payoff came from real model behaviour the loop had to absorb. Three shapes showed up in eval runs that a rigid parser rejected: an action with no code fence, `args` as a bare string instead of an object, and — from DeepSeek-V3 — a flat action with the parameters at the top level rather than nested under `args`. Each was silently producing an empty diagnosis. Owning the parser meant tolerating all three in a few lines, with a test per shape. Inside a framework this would have been an upstream issue.

**Given up.** No durable checkpointing — a crashed run restarts from the beginning. No branching or parallel tool execution. No built-in tracing UI; observability is what `query_logs` and the transcript provide.

**When to switch:** durable checkpointing across process restarts, or genuinely branching control flow. Neither is needed for a single-purpose agent, and the tool interface is small enough that porting it is a contained job.
