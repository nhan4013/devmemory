"""Ingestion worker: polls the Postgres job queue (FOR UPDATE SKIP LOCKED) and drives
documents through the state machine:
pending -> parsing -> chunking -> embedding -> ready | failed.

Run: python -m worker.main [--drain]
  --drain: process until queue is empty, then exit (default: poll forever).
"""

import argparse
import asyncio
import subprocess
from pathlib import Path

import sentry_sdk
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import Chunk
from app.settings import settings
from app.vectorstore import delete_document_points, ensure_collection, get_client, upsert_chunks
from worker.parsers import parse_commit, parse_markdown

CLAIM_SQL = text("""
    UPDATE jobs SET state = 'running', locked_at = now(), attempts = attempts + 1
    WHERE id = (
        SELECT id FROM jobs WHERE state = 'pending'
        ORDER BY priority DESC, created_at
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    RETURNING id, doc_id, attempts, max_attempts
""")

# claim is committed (short transactions); a worker crash leaves the job 'running',
# so anything stuck longer than the visibility timeout goes back to 'pending'
REQUEUE_STALE_SQL = text("""
    UPDATE jobs SET state = 'pending'
    WHERE state = 'running' AND locked_at < now() - interval '5 minutes'
""")


async def _set_doc_status(session: AsyncSession, doc_id: int, status: str) -> None:
    await session.execute(
        text("UPDATE documents SET status = :s WHERE id = :id"), {"s": status, "id": doc_id}
    )
    await session.commit()


def _load_raw(raw_uri: str) -> tuple[str, str]:
    """Return (raw_text, kind): 'git:<repo>#<sha>' -> commit, *.py -> py, else md."""
    if raw_uri.startswith("git:"):
        repo, sha = raw_uri[4:].rsplit("#", 1)
        out = subprocess.run(
            ["git", "-C", repo, "show", "--patch", "--format=%B", sha],
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout, "commit"
    kind = "py" if raw_uri.endswith(".py") else "md"
    return Path(raw_uri).read_text(), kind


async def _process_document(session: AsyncSession, doc_id: int) -> int:
    row = (
        await session.execute(text("SELECT raw_uri FROM documents WHERE id = :id"), {"id": doc_id})
    ).one()

    await _set_doc_status(session, doc_id, "parsing")
    sentry_sdk.set_tag("stage", "parsing")
    raw, kind = _load_raw(row.raw_uri)

    await _set_doc_status(session, doc_id, "chunking")
    sentry_sdk.set_tag("stage", "chunking")
    if kind == "commit":
        chunks = parse_commit(raw)
    elif kind == "py":
        from worker.code_chunker import parse_python  # lazy: tree-sitter import

        chunks = parse_python(raw, path=row.raw_uri)
    else:
        chunks = parse_markdown(raw)

    # retry-safe: wipe any chunks from a previous partial attempt
    await session.execute(text("DELETE FROM chunks WHERE document_id = :id"), {"id": doc_id})
    rows = [Chunk(document_id=doc_id, ordinal=ordinal, **c) for ordinal, c in enumerate(chunks)]
    session.add_all(rows)
    await session.commit()

    if not rows:  # empty file (e.g. bare __init__.py) -> nothing to embed
        await session.execute(
            text("UPDATE documents SET status = 'ready' WHERE id = :id"), {"id": doc_id}
        )
        await session.commit()
        return 0

    await _set_doc_status(session, doc_id, "embedding")
    sentry_sdk.set_tag("stage", "embedding")
    from ml.embedder import embed  # lazy: ~2.3 GB model, load only when there is work

    vectors = await asyncio.to_thread(embed, [r.content for r in rows])
    client = get_client()
    ensure_collection(client)
    delete_document_points(client, doc_id)  # retry-safe, mirrors the chunk wipe above
    upsert_chunks(
        client,
        [
            (str(r.id), vec, {"document_id": doc_id, "chunk_type": r.chunk_type})
            for r, vec in zip(rows, vectors, strict=True)
        ],
    )

    await session.execute(
        text("UPDATE documents SET status = 'ready' WHERE id = :id"), {"id": doc_id}
    )
    await session.commit()
    return len(chunks)


async def run_one() -> bool:
    """Claim and process a single job. Returns False when the queue is empty."""
    async with SessionLocal() as session:
        await session.execute(REQUEUE_STALE_SQL)
        job = (await session.execute(CLAIM_SQL)).first()
        await session.commit()
        if job is None:
            return False

    sentry_sdk.set_tag("doc_id", job.doc_id)
    try:
        async with SessionLocal() as session:
            n = await _process_document(session, job.doc_id)
            await session.execute(
                text("UPDATE jobs SET state = 'done' WHERE id = :id"), {"id": job.id}
            )
            await session.commit()
        print(f"job {job.id}: doc {job.doc_id} ready ({n} chunks)")
    except Exception as e:
        sentry_sdk.capture_exception(e)
        final = job.attempts >= job.max_attempts
        async with SessionLocal() as session:
            await session.execute(
                text("UPDATE jobs SET state = :s WHERE id = :id"),
                {"s": "failed" if final else "pending", "id": job.id},
            )
            if final:
                await session.execute(
                    text("UPDATE documents SET status = 'failed' WHERE id = :id"),
                    {"id": job.doc_id},
                )
            await session.commit()
        print(f"job {job.id}: doc {job.doc_id} {'FAILED' if final else 'retry queued'} — {e}")
    return True


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--drain", action="store_true", help="exit when queue is empty")
    args = parser.parse_args()

    if settings.sentry_dsn:
        sentry_sdk.init(dsn=settings.sentry_dsn)

    while True:
        worked = await run_one()
        if not worked:
            if args.drain:
                return
            await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())
