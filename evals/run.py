"""Eval harness: run the ReAct agent on planted-bug cases across models, then
LLM-as-judge scores DIAGNOSIS and FIX separately, one criterion at a time.

Judge-bias mitigations (Zheng et al., MT-Bench): temperature=0, per-criterion
binary verdicts instead of holistic scores, judge model independent of the
candidates. Position bias doesn't apply (absolute scoring, not pairwise).

Run: python -m evals.run [--models m1,m2] [--judge model] [--threshold 0.6]
Writes evals/results.json + reports/evals.md; exits 1 if any model's mean
diagnosis score falls below the threshold (CI regression gate).
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import yaml
from openai import AsyncOpenAI

from agent.react import run_agent
from app.settings import settings

CASES_DIR = Path("evals/cases")
RESULTS = Path("evals/results.json")
DASHBOARD = Path("reports/evals.md")

DEFAULT_MODELS = ["claude-haiku-4-5-20251001", "deepseek-ai/DeepSeek-V3"]
# Judge choice is validated by evals/calibrate.py against hand-labelled probes.
# chatgpt-4o-latest failed calibration here (marked a textbook TOCTOU diagnosis FAIL);
# claude-opus-4-5 passes. It shares a family with one candidate, so self-preference
# bias is a known residual risk — the calibration probes bound it.
DEFAULT_JUDGE = "claude-opus-4-5"

TASK_TEMPLATE = """\
Bug report:
{symptom}

Investigate the referenced file with your tools and finish with a diagnosis and a fix.
"""

JUDGE_PROMPT = """\
You are grading a debugging agent's answer against ONE criterion.
Criterion: {criterion}

Agent's {section}:
{answer}

Does the {section} satisfy the criterion? Reply with exactly one word: PASS or FAIL.
"""


async def judge_criteria(
    client: AsyncOpenAI, judge_model: str, section: str, answer: str, criteria: list[str]
) -> list[bool]:
    verdicts = []
    for criterion in criteria:
        resp = await client.chat.completions.create(
            model=judge_model,
            temperature=0,
            max_tokens=5,
            messages=[
                {
                    "role": "user",
                    "content": JUDGE_PROMPT.format(
                        criterion=criterion, section=section, answer=answer or "(empty)"
                    ),
                }
            ],
        )
        verdicts.append("PASS" in (resp.choices[0].message.content or "").upper())
    return verdicts


async def run_case(case: dict, model: str, judge: AsyncOpenAI, judge_model: str) -> dict:
    t0 = time.perf_counter()
    result = await run_agent(TASK_TEMPLATE.format(symptom=case["symptom"]), model=model)
    elapsed = time.perf_counter() - t0

    diag_verdicts = await judge_criteria(
        judge, judge_model, "diagnosis", result.diagnosis, case["diagnosis_criteria"]
    )
    fix_verdicts = await judge_criteria(judge, judge_model, "fix", result.fix, case["fix_criteria"])
    cost = (
        result.tokens_in * settings.llm_price_in + result.tokens_out * settings.llm_price_out
    ) / 1_000_000
    return {
        "case": case["name"],
        "model": model,
        "finished": result.finished,
        "steps": result.steps,
        "diagnosis_score": sum(diag_verdicts) / len(diag_verdicts),
        "fix_correct": all(fix_verdicts),
        "latency_s": round(elapsed, 1),
        "tokens_in": result.tokens_in,
        "tokens_out": result.tokens_out,
        "cost_usd": round(cost, 5),
        "diagnosis": result.diagnosis,
        "fix": result.fix,
        # last turn kept for debugging runs that never reached finish()
        "last_turn": result.transcript[-1]["content"][:500] if result.transcript else "",
    }


def dashboard(rows: list[dict], judge_model: str) -> str:
    lines = [
        "# Eval dashboard — agent debugging benchmark",
        "",
        f"Judge: `{judge_model}` (temperature=0, per-criterion PASS/FAIL;"
        " diagnosis and fix scored separately)",
        "",
        "| model | case | finished | diagnosis | fix | steps | latency | tokens in→out | cost |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['model']} | {r['case']} | {'✅' if r['finished'] else '⏱'} |"
            f" {r['diagnosis_score']:.2f} |"
            f" {'✅' if r['fix_correct'] else '❌'} | {r['steps']} | {r['latency_s']}s |"
            f" {r['tokens_in']}→{r['tokens_out']} | ${r['cost_usd']} |"
        )
    lines += [
        "",
        "## Per-model averages",
        "",
        "| model | diagnosis avg | fix pass rate | completion rate | total cost |",
        "|---|---|---|---|---|",
    ]
    for m in sorted({r["model"] for r in rows}):
        rs = [r for r in rows if r["model"] == m]
        lines.append(
            f"| {m} | {sum(r['diagnosis_score'] for r in rs) / len(rs):.2f} |"
            f" {sum(r['fix_correct'] for r in rs)}/{len(rs)} |"
            f" {sum(r['finished'] for r in rs)}/{len(rs)} |"
            f" ${sum(r['cost_usd'] for r in rs):.4f} |"
        )
    return "\n".join(lines) + "\n"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=",".join(DEFAULT_MODELS))
    ap.add_argument("--judge", default=DEFAULT_JUDGE)
    ap.add_argument("--threshold", type=float, default=0.5, help="min mean diagnosis score")
    args = ap.parse_args()
    models = [m.strip() for m in args.models.split(",") if m.strip()]

    cases = [yaml.safe_load(p.read_text()) for p in sorted(CASES_DIR.glob("*.yaml"))]
    judge = AsyncOpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key)

    rows = []
    try:
        for model in models:
            for case in cases:
                print(f"[{model}] {case['name']} ...", flush=True)
                row = await run_case(case, model, judge, args.judge)
                print(
                    f"  diagnosis {row['diagnosis_score']:.2f}"
                    f" fix {'PASS' if row['fix_correct'] else 'FAIL'} ({row['steps']} steps)"
                )
                rows.append(row)
    finally:
        await judge.close()

    RESULTS.write_text(json.dumps(rows, ensure_ascii=False, indent=2))
    DASHBOARD.parent.mkdir(exist_ok=True)
    DASHBOARD.write_text(dashboard(rows, args.judge))
    print(f"\nwrote {RESULTS} + {DASHBOARD}")

    for m in models:
        rs = [r for r in rows if r["model"] == m]
        mean = sum(r["diagnosis_score"] for r in rs) / len(rs)
        if mean < args.threshold:
            print(f"REGRESSION: {m} mean diagnosis {mean:.2f} < {args.threshold}")
            sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
