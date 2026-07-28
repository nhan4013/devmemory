"""Query pipeline: hybrid retrieve (top-20) -> cross-encoder rerank (top-5)
-> LLM generation with citations, streamed as events.

Yields dicts: {"type": "meta", ...} once, {"type": "token", ...} per token,
{"type": "done", ...} last (latencies, tokens, cost). Logs to query_logs.
"""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator

from openai import AsyncOpenAI

from app.db import SessionLocal
from app.models import QueryLog
from app.search import hybrid_search
from app.settings import settings

SYSTEM_PROMPT = """\
You are DevMemory, answering questions from the user's own notes, code and commits.
Use ONLY the numbered sources below. Cite them inline as [1], [2] etc. after each claim.
If the sources don't contain the answer, say so briefly. Answer in the user's language.
"""


def build_prompt(query: str, sources: list[dict], lessons_block: str = "") -> str:
    blocks = [
        f"[{i}] ({s['chunk_type']}) {s['title']}\n{s['content']}" for i, s in enumerate(sources, 1)
    ]
    prefix = f"{lessons_block}\n" if lessons_block else ""
    return prefix + "Sources:\n\n" + "\n\n---\n\n".join(blocks) + f"\n\nQuestion: {query}"


async def answer(query: str, top_k: int = 5) -> AsyncIterator[dict]:
    trace_id = uuid.uuid4().hex[:12]
    latencies: dict[str, int] = {}

    t0 = time.perf_counter()
    candidates = await hybrid_search(query, n=20, depth=20)
    latencies["retrieve_ms"] = int((time.perf_counter() - t0) * 1000)

    from agent import lessons as lessons_mod

    lessons = await lessons_mod.active()

    t0 = time.perf_counter()
    if candidates:
        from ml.reranker import rerank  # lazy: ~2.3 GB cross-encoder

        # ponytail: rerank only the top 10 RRF candidates — CPU cross-encoder costs
        # ~650ms/pair; widen back to 20 on GPU or a rerank API
        pool = candidates[:10]
        # truncate for scoring only; full content still goes to the LLM prompt
        scores = await asyncio.to_thread(rerank, query, [c["content"][:1000] for c in pool])
        ranked = sorted(zip(pool, scores, strict=True), key=lambda p: p[1], reverse=True)
        sources = [c for c, _ in ranked[:top_k]]
    else:
        sources = []
    latencies["rerank_ms"] = int((time.perf_counter() - t0) * 1000)

    yield {
        "type": "meta",
        "trace_id": trace_id,
        "sources": [
            {
                "n": i,
                "chunk_id": s["chunk_id"],
                "title": s["title"],
                "raw_uri": s["raw_uri"],
                "chunk_type": s["chunk_type"],
            }
            for i, s in enumerate(sources, 1)
        ],
        "lessons_applied": [item["text"] for item in lessons],
    }

    t0 = time.perf_counter()
    client = AsyncOpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key)
    tokens_in = tokens_out = 0
    try:
        stream = await client.chat.completions.create(
            model=settings.llm_model,
            stream=True,
            stream_options={"include_usage": True},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": build_prompt(query, sources, lessons_mod.as_prompt_block(lessons)),
                },
            ],
        )
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield {"type": "token", "text": chunk.choices[0].delta.content}
            if chunk.usage:
                tokens_in = chunk.usage.prompt_tokens or 0
                tokens_out = chunk.usage.completion_tokens or 0
    finally:
        await client.close()
    latencies["generate_ms"] = int((time.perf_counter() - t0) * 1000)

    cost = (tokens_in * settings.llm_price_in + tokens_out * settings.llm_price_out) / 1_000_000

    # count applications so an unhelpful lesson shows up in the data, not just in vibes
    await lessons_mod.mark_used([item["id"] for item in lessons])

    async with SessionLocal() as session:
        session.add(
            QueryLog(
                trace_id=trace_id,
                query=query,
                stage_latencies={**latencies, "lessons_applied": len(lessons)},
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost=cost,
            )
        )
        await session.commit()

    yield {
        "type": "done",
        "trace_id": trace_id,
        "latencies": latencies,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": round(cost, 6),
    }
