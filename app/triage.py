"""Stack-trace triage: normalize -> embed -> find similar past errors + related
notes -> LLM diagnosis. Stores the error (dedup by similarity) and the proposed
diagnosis in errors/resolutions; confirmed_by_human stays false until reviewed.
"""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator

from openai import AsyncOpenAI
from qdrant_client import AsyncQdrantClient, models
from sqlalchemy import text

from app.db import SessionLocal
from app.models import Error, Resolution
from app.search import hybrid_search
from app.settings import settings
from ml.embedder import DIM
from ml.traces import normalize_trace

ERROR_COLLECTION = "errors"
DUP_THRESHOLD = 0.95  # cosine: above this it's the same bug recurring

TRIAGE_PROMPT = """\
You are DevMemory's debugging assistant. A developer pasted a stack trace.
Using the similar past errors (with their previous diagnoses) and the developer's
own notes below, propose a diagnosis: likely root cause, and where to look first.
Cite past errors as [E1], [E2]... and notes as [1], [2]... Be concise.
If nothing matches, say the error looks new and reason from the trace alone.
Answer in Vietnamese (the developer's working language); keep technical terms in English.
"""


async def _similar_errors(client: AsyncQdrantClient, vector: list[float]) -> list[dict]:
    if not await client.collection_exists(ERROR_COLLECTION):
        await client.create_collection(
            ERROR_COLLECTION,
            vectors_config=models.VectorParams(size=DIM, distance=models.Distance.COSINE),
        )
        return []
    res = await client.query_points(ERROR_COLLECTION, query=vector, limit=3)
    hits = [(str(p.id), p.score) for p in res.points]
    if not hits:
        return []
    async with SessionLocal() as session:
        rows = (
            await session.execute(
                text("""
                    SELECT e.id::text AS id, e.normalized_trace, e.exception_type,
                           e.occurrences, r.diagnosis
                    FROM errors e
                    LEFT JOIN LATERAL (
                        SELECT diagnosis FROM resolutions
                        WHERE error_id = e.id ORDER BY created_at DESC LIMIT 1
                    ) r ON true
                    WHERE e.id::text = ANY(:ids)
                """),
                {"ids": [h[0] for h in hits]},
            )
        ).all()
    by_id = {r.id: r for r in rows}
    return [
        {
            "error_id": eid,
            "score": round(score, 3),
            "exception_type": by_id[eid].exception_type,
            "normalized_trace": by_id[eid].normalized_trace,
            "occurrences": by_id[eid].occurrences,
            "diagnosis": by_id[eid].diagnosis,
        }
        for eid, score in hits
        if eid in by_id
    ]


async def triage(raw_trace: str) -> AsyncIterator[dict]:
    trace_id = uuid.uuid4().hex[:12]
    latencies: dict[str, int] = {}
    norm = normalize_trace(raw_trace)

    t0 = time.perf_counter()
    from ml.embedder import embed  # lazy: heavy model

    vector = (await asyncio.to_thread(embed, [norm["normalized"]]))[0]
    qdrant = AsyncQdrantClient(url=settings.qdrant_url)
    try:
        similar = await _similar_errors(qdrant, vector)

        # dedup: near-identical trace -> same bug recurring, bump the counter
        if similar and similar[0]["score"] >= DUP_THRESHOLD:
            error_id = similar[0]["error_id"]
            async with SessionLocal() as session:
                await session.execute(
                    text("UPDATE errors SET occurrences = occurrences + 1 WHERE id = :id"),
                    {"id": error_id},
                )
                await session.commit()
        else:
            async with SessionLocal() as session:
                err = Error(
                    raw_trace=raw_trace,
                    normalized_trace=norm["normalized"],
                    exception_type=norm["exception_type"],
                    top_frame=norm["top_frame"],
                )
                session.add(err)
                await session.commit()
                error_id = str(err.id)
            await qdrant.upsert(
                ERROR_COLLECTION,
                points=[
                    models.PointStruct(
                        id=error_id,
                        vector=vector,
                        payload={"exception_type": norm["exception_type"]},
                    )
                ],
            )
    finally:
        await qdrant.close()
    latencies["similar_ms"] = int((time.perf_counter() - t0) * 1000)

    t0 = time.perf_counter()
    notes = await hybrid_search(f"{norm['exception_type']} {norm['top_frame']}", n=5, depth=20)
    latencies["notes_ms"] = int((time.perf_counter() - t0) * 1000)

    yield {
        "type": "meta",
        "trace_id": trace_id,
        "error_id": error_id,
        "exception_type": norm["exception_type"],
        "top_frame": norm["top_frame"],
        "similar": [
            {k: e[k] for k in ("error_id", "score", "exception_type", "occurrences")}
            for e in similar
        ],
        "notes": [
            {"n": i, "title": s["title"], "raw_uri": s["raw_uri"]} for i, s in enumerate(notes, 1)
        ],
    }

    from agent import lessons as lessons_mod

    lessons = await lessons_mod.active()

    blocks = ["## Stack trace\n" + raw_trace.strip()]
    if lessons:
        blocks.insert(0, lessons_mod.as_prompt_block(lessons))
    if similar:
        blocks.append(
            "## Similar past errors\n"
            + "\n\n".join(
                f"[E{i}] (seen {e['occurrences']}x, similarity {e['score']})\n"
                f"{e['normalized_trace']}\n"
                f"Previous diagnosis: {e['diagnosis'] or 'none recorded'}"
                for i, e in enumerate(similar, 1)
            )
        )
    if notes:
        blocks.append(
            "## Developer notes\n"
            + "\n\n".join(
                f"[{i}] {s['title']}\n{s['content'][:1500]}" for i, s in enumerate(notes, 1)
            )
        )

    t0 = time.perf_counter()
    llm = AsyncOpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key)
    diagnosis_parts: list[str] = []
    try:
        stream = await llm.chat.completions.create(
            model=settings.llm_model,
            stream=True,
            messages=[
                {"role": "system", "content": TRIAGE_PROMPT},
                {"role": "user", "content": "\n\n".join(blocks)},
            ],
        )
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                diagnosis_parts.append(chunk.choices[0].delta.content)
                yield {"type": "token", "text": chunk.choices[0].delta.content}
    finally:
        await llm.close()
    latencies["generate_ms"] = int((time.perf_counter() - t0) * 1000)

    await lessons_mod.mark_used([item["id"] for item in lessons])

    async with SessionLocal() as session:
        session.add(Resolution(error_id=uuid.UUID(error_id), diagnosis="".join(diagnosis_parts)))
        await session.commit()

    yield {
        "type": "done",
        "trace_id": trace_id,
        "error_id": error_id,
        "latencies": latencies,
        "lessons_applied": len(lessons),
    }
