"""Retrieval quality on the golden set — recall@k and MRR per configuration.

This exists to replace an anecdote with a measurement. "Hybrid beats full-text"
was previously supported by two hand-picked queries; here every configuration
answers the same questions and the numbers decide.

Run: python -m evals.retrieval [--k 5] [--sweep-rrf]
Writes reports/retrieval.md.
"""

import argparse
import asyncio
from pathlib import Path

import yaml

from app.search import fts_top, rrf_fuse, vector_top
from app.settings import settings

GOLDEN = Path("evals/golden_set.yaml")
REPORT = Path("reports/retrieval.md")
DEPTH = 20  # candidates each retriever contributes before fusion
RERANK_POOL = 10  # matches the production pipeline's CPU budget


async def _chunk_text(chunk_ids: list[str]) -> dict[str, str]:
    """Chunk bodies in one round-trip, so scoring does not dominate the timing."""
    if not chunk_ids:
        return {}
    from sqlalchemy import text

    from app.db import SessionLocal

    async with SessionLocal() as session:
        rows = (
            await session.execute(
                text("SELECT id::text AS id, content FROM chunks WHERE id::text = ANY(:ids)"),
                {"ids": chunk_ids},
            )
        ).all()
    return {r.id: r.content for r in rows}


def _rank_of_hit(ordered_ids: list[str], bodies: dict[str, str], needle: object) -> int | None:
    """1-based rank of the first chunk containing the needle, or None.

    The needle is coerced to str because YAML silently types an unquoted `210` as
    an int — a trap the next person editing the golden set would hit too.
    """
    needle = str(needle)
    for rank, chunk_id in enumerate(ordered_ids, 1):
        if needle in bodies.get(chunk_id, ""):
            return rank
    return None


async def _configs(question: str, rrf_k: int) -> dict[str, list[str]]:
    """Ordered chunk ids per configuration, for one question."""
    vec, fts = await asyncio.gather(vector_top(question, DEPTH), fts_top(question, DEPTH))
    hybrid = rrf_fuse([vec, fts], rrf_k)
    return {"fts": fts, "vector": vec, "hybrid": hybrid}


async def _reranked(question: str, hybrid_ids: list[str], bodies: dict[str, str]) -> list[str]:
    from ml.reranker import rerank

    pool = hybrid_ids[:RERANK_POOL]
    if not pool:
        return []
    scores = await asyncio.to_thread(rerank, question, [bodies.get(i, "")[:1000] for i in pool])
    ranked = sorted(zip(pool, scores, strict=True), key=lambda p: p[1], reverse=True)
    return [i for i, _ in ranked]


def _summarise(ranks: list[int | None], k: int) -> dict:
    hits = [r for r in ranks if r is not None]
    return {
        "recall_at_1": sum(1 for r in hits if r == 1) / len(ranks),
        f"recall_at_{k}": sum(1 for r in hits if r <= k) / len(ranks),
        # MRR over all questions: a miss contributes 0, which is the honest treatment
        "mrr": sum(1 / r for r in hits) / len(ranks),
        "misses": len(ranks) - sum(1 for r in hits if r <= k),
    }


async def evaluate(cases: list[dict], k: int, rrf_k: int, with_rerank: bool) -> dict:
    per_config: dict[str, list[int | None]] = {c: [] for c in ("fts", "vector", "hybrid")}
    if with_rerank:
        per_config["hybrid+rerank"] = []
    per_case = []

    for case in cases:
        configs = await _configs(case["question"], rrf_k)
        all_ids = {i for ids in configs.values() for i in ids}
        bodies = await _chunk_text(sorted(all_ids))

        if with_rerank:
            configs["hybrid+rerank"] = await _reranked(case["question"], configs["hybrid"], bodies)

        row = {"id": case["id"], "kind": case["kind"]}
        for name, ids in configs.items():
            rank = _rank_of_hit(ids, bodies, case["must_contain"])
            per_config[name].append(rank)
            row[name] = rank
        per_case.append(row)
        print(f"  {case['id']:<26} " + "  ".join(f"{n}={row[n] or '—'}" for n in per_config))

    return {
        "overall": {name: _summarise(ranks, k) for name, ranks in per_config.items()},
        "per_case": per_case,
        "configs": list(per_config),
    }


def by_kind(result: dict, k: int) -> dict:
    kinds = sorted({row["kind"] for row in result["per_case"]})
    out = {}
    for kind in kinds:
        rows = [r for r in result["per_case"] if r["kind"] == kind]
        out[kind] = {
            name: _summarise([r[name] for r in rows], k)[f"recall_at_{k}"]
            for name in result["configs"]
        }
        out[kind]["n"] = len(rows)
    return out


def render(result: dict, kinds: dict, k: int, rrf_k: int, sweep: dict | None) -> str:
    configs = result["configs"]
    lines = [
        "# Retrieval quality on the golden set",
        "",
        f"{len(result['per_case'])} questions · depth {DEPTH} per retriever · RRF k={rrf_k}"
        f" · rerank pool {RERANK_POOL}",
        "",
        "A question counts as answered when a retrieved chunk contains the expected"
        " substring. Chunk UUIDs are not used as keys — re-indexing a changed file mints"
        " new ones, so a UUID-keyed golden set would rot on the next commit.",
        "",
        "## Overall",
        "",
        f"| config | recall@1 | recall@{k} | MRR | misses |",
        "|---|---|---|---|---|",
    ]
    for name in configs:
        s = result["overall"][name]
        lines.append(
            f"| {name} | {s['recall_at_1']:.2f} | {s[f'recall_at_{k}']:.2f} |"
            f" {s['mrr']:.3f} | {s['misses']} |"
        )

    lines += [
        "",
        f"## recall@{k} by question type",
        "",
        "| type | n | " + " | ".join(configs) + " |",
        "|---|---|" + "---|" * len(configs),
    ]
    for kind, row in kinds.items():
        lines.append(
            f"| {kind} | {row['n']} | " + " | ".join(f"{row[c]:.2f}" for c in configs) + " |"
        )

    if sweep:
        lines += [
            "",
            "## RRF k sweep (hybrid, no rerank)",
            "",
            f"| k | recall@{k} | MRR |",
            "|---|---|---|",
        ]
        for kk, s in sweep.items():
            lines.append(f"| {kk} | {s[f'recall_at_{k}']:.2f} | {s['mrr']:.3f} |")

    lines += [
        "",
        "## Per question",
        "",
        "| id | type | " + " | ".join(configs) + " |",
        "|---|---|" + "---|" * len(configs),
    ]
    for row in result["per_case"]:
        lines.append(
            f"| {row['id']} | {row['kind']} | "
            + " | ".join(str(row[c]) if row[c] else "—" for c in configs)
            + " |"
        )
    lines.append("")
    lines.append("Cells are the rank at which the expected content appeared; — means not found.")
    return "\n".join(lines) + "\n"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=5, help="recall@k cutoff")
    ap.add_argument("--sweep-rrf", action="store_true", help="also sweep the RRF constant")
    ap.add_argument("--no-rerank", action="store_true", help="skip the cross-encoder (fast)")
    args = ap.parse_args()

    cases = yaml.safe_load(GOLDEN.read_text())
    print(f"{len(cases)} golden questions\n")
    result = await evaluate(cases, args.k, settings.rrf_k, with_rerank=not args.no_rerank)

    sweep = None
    if args.sweep_rrf:
        print("\nRRF k sweep:")
        sweep = {}
        # The range goes low deliberately: with two retrievers, a change in k only
        # reorders results when 1/(k+r) crosses between "top of one list" and
        # "present in both", which happens at very small k. Sweeping 10..100 alone
        # would show a flat line and invite the wrong conclusion that k is inert.
        for kk in (1, 2, 5, 10, 30, 60, 100):
            r = await evaluate(cases, args.k, kk, with_rerank=False)
            sweep[kk] = r["overall"]["hybrid"]
            print(f"  k={kk}: recall@{args.k}={sweep[kk][f'recall_at_{args.k}']:.2f}")

    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(render(result, by_kind(result, args.k), args.k, settings.rrf_k, sweep))
    print(f"\nwrote {REPORT}")
    for name in result["configs"]:
        s = result["overall"][name]
        print(f"  {name:<15} recall@{args.k}={s[f'recall_at_{args.k}']:.2f} MRR={s['mrr']:.3f}")


if __name__ == "__main__":
    asyncio.run(main())
