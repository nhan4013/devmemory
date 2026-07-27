"""Hybrid retrieval: parallel Postgres FTS + Qdrant vector search, fused with RRF.

Postgres is the source of truth: vector hits are joined back by chunk_id, so
orphaned Qdrant points (from deleted documents) drop out naturally.
"""

import asyncio

from qdrant_client import AsyncQdrantClient
from sqlalchemy import text

from app.db import SessionLocal
from app.settings import settings
from app.vectorstore import COLLECTION

FTS_TOP_SQL = text("""
    SELECT c.id::text AS chunk_id
    FROM chunks c, websearch_to_tsquery('english', :query) q
    WHERE c.content_tsv @@ q
    ORDER BY ts_rank(c.content_tsv, q) DESC
    LIMIT :n
""")

FETCH_CHUNKS_SQL = text("""
    SELECT c.id::text AS chunk_id, c.content, c.chunk_type, d.title, d.raw_uri
    FROM chunks c JOIN documents d ON d.id = c.document_id
    WHERE c.id::text = ANY(:ids)
""")


async def fts_top(query: str, n: int) -> list[str]:
    async with SessionLocal() as session:
        rows = (await session.execute(FTS_TOP_SQL, {"query": query, "n": n})).all()
    return [r.chunk_id for r in rows]


async def vector_top(query: str, n: int) -> list[str]:
    from ml.embedder import embed  # lazy: heavy model, only load on hybrid path

    vec = (await asyncio.to_thread(embed, [query]))[0]
    client = AsyncQdrantClient(url=settings.qdrant_url)
    try:
        res = await client.query_points(COLLECTION, query=vec, limit=n)
    finally:
        await client.close()
    return [str(p.id) for p in res.points]


def rrf_fuse(rankings: list[list[str]], k: int) -> list[str]:
    """Reciprocal Rank Fusion: score(d) = sum over rankings of 1/(k + rank)."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda d: scores[d], reverse=True)


async def hybrid_search(query: str, n: int = 5, depth: int = 20) -> list[dict]:
    vec_ids, fts_ids = await asyncio.gather(vector_top(query, depth), fts_top(query, depth))
    fused = rrf_fuse([vec_ids, fts_ids], settings.rrf_k)[: n * 2]  # slack for orphan drop

    async with SessionLocal() as session:
        rows = (await session.execute(FETCH_CHUNKS_SQL, {"ids": fused})).all()
    by_id = {r.chunk_id: r for r in rows}
    results = []
    for cid in fused:
        r = by_id.get(cid)
        if r is None:  # orphaned Qdrant point, document was deleted
            continue
        matched = [s for s, ids in (("vector", vec_ids), ("fts", fts_ids)) if cid in ids]
        results.append(
            {
                "chunk_id": cid,
                "content": r.content,
                "chunk_type": r.chunk_type,
                "title": r.title,
                "raw_uri": r.raw_uri,
                "matched": "+".join(matched),
            }
        )
    return results[:n]
