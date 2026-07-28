# ADR 0005 — Calibrate the judge before trusting its scores

**Status:** accepted · **Date:** 2026-07-27

## Context

The eval harness scores agent output with an LLM judge. The published failure modes are well documented (Zheng et al., MT-Bench): position bias, verbosity bias, self-preference bias. The usual mitigations — temperature 0, per-criterion binary verdicts rather than a holistic score, a judge from a different model family — were applied from the start.

They were not enough. The first full eval run returned near-zero diagnosis scores across the board. Reading the transcripts showed the agent's answers were **correct**: a clean TOCTOU diagnosis, a correct blocking-`time.sleep` diagnosis. The judge was wrong, not the agent.

## Decision

Treat the judge as a component under test. `evals/calibrate.py` holds hand-labelled probes — three answers that must PASS, two that must FAIL — and any judge that disagrees with a single label exits non-zero. Judge scores are only meaningful after that gate passes.

`chatgpt-4o-latest` (via this gateway) failed calibration by marking a textbook TOCTOU diagnosis as FAIL. `claude-opus-4-5` passes 5/5 and is now the default.

## Consequences

**Gained.** A judge regression is caught by the calibration probes instead of appearing as a phantom quality drop in the agent. The negative probes matter as much as the positive ones — they catch a judge that passes everything, which is the failure mode that quietly makes an eval suite useless.

**Given up.** Five extra judge calls per calibration run. The probes are hand-written and only cover the criteria styles currently in use; a new kind of criterion needs a new probe. The chosen judge shares a model family with one candidate, so self-preference bias remains a residual risk — bounded, not eliminated, by the probes.

**The generalizable lesson:** an uncalibrated LLM judge produces numbers, not measurements. The bias mitigations in the literature address *how the judge is prompted*; they say nothing about whether that particular model can grade that particular criterion at all. Only labelled probes answer that.
