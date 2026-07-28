"""devmem CLI: ingest markdown files / git repos, search via Postgres FTS.

devmem ingest <path>   .md files (recursive) + git log if <path> is a repo
devmem search <query>  full-text search (websearch syntax: quotes, OR, -exclude)
"""

import argparse
import asyncio
import hashlib
import subprocess
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import Document, Job

SEARCH_SQL = text("""
    SELECT d.title, d.raw_uri, c.chunk_type,
           ts_rank(c.content_tsv, q) AS rank,
           ts_headline('english', c.content, q,
                       'StartSel=**, StopSel=**, MaxWords=30, MinWords=10') AS snippet
    FROM chunks c
    JOIN documents d ON d.id = c.document_id,
         websearch_to_tsquery('english', :query) q
    WHERE c.content_tsv @@ q
    ORDER BY rank DESC
    LIMIT :n
""")


async def _get_or_create_source(session: AsyncSession, type_: str, uri: str) -> int:
    row = (
        await session.execute(text("SELECT id FROM sources WHERE uri = :uri"), {"uri": uri})
    ).first()
    if row:
        return row.id
    row = (
        await session.execute(
            text("INSERT INTO sources (type, uri) VALUES (:t, :uri) RETURNING id"),
            {"t": type_, "uri": uri},
        )
    ).one()
    return row.id


async def _queue_document(
    session: AsyncSession, source_id: int, title: str, raw_uri: str, file_hash: str
) -> bool:
    """Insert document + job. Returns False if this exact content is already ingested."""
    dup = (
        await session.execute(
            text("SELECT 1 FROM documents WHERE file_hash = :h"), {"h": file_hash}
        )
    ).first()
    if dup:
        return False

    # same path, different content -> file changed: drop the stale version
    old = (
        await session.execute(text("SELECT id FROM documents WHERE raw_uri = :u"), {"u": raw_uri})
    ).first()
    if old:
        await session.execute(text("DELETE FROM jobs WHERE doc_id = :id"), {"id": old.id})
        await session.execute(text("DELETE FROM chunks WHERE document_id = :id"), {"id": old.id})
        await session.execute(text("DELETE FROM documents WHERE id = :id"), {"id": old.id})

    doc = Document(source_id=source_id, title=title, raw_uri=raw_uri, file_hash=file_hash)
    session.add(doc)
    await session.flush()
    session.add(Job(doc_id=doc.id))
    return True


def _collect(path: Path, pattern: str) -> list[Path]:
    # skip hidden dirs (.venv, .git) and their vendored files
    return sorted(
        f
        for f in path.rglob(pattern)
        if not any(part.startswith(".") for part in f.relative_to(path).parts)
    )


async def ingest(path: Path) -> None:
    if path.suffix in (".md", ".py"):
        files = [path]
    else:
        files = _collect(path, "*.md") + _collect(path, "*.py")
    added = skipped = 0

    async with SessionLocal() as session:
        if files:
            source_id = await _get_or_create_source(session, "note", str(path))
            for f in files:
                h = hashlib.sha256(f.read_bytes()).hexdigest()
                if await _queue_document(session, source_id, f.name, str(f), h):
                    added += 1
                else:
                    skipped += 1

        if (path / ".git").is_dir():
            source_id = await _get_or_create_source(session, "repo", str(path))
            log = subprocess.run(
                ["git", "-C", str(path), "log", "--format=%H%x09%s"],
                capture_output=True,
                text=True,
                check=True,
            )
            for line in log.stdout.splitlines():
                sha, _, subject = line.partition("\t")
                # commit sha is already a content hash -> natural idempotency key
                if await _queue_document(
                    session, source_id, subject, f"git:{path}#{sha}", f"commit:{sha}"
                ):
                    added += 1
                else:
                    skipped += 1

        await session.commit()

    print(f"queued {added} document(s), skipped {skipped} (already ingested)")
    if added:
        print("run the worker to index them: python -m worker.main --drain")


async def search(query: str, n: int) -> None:
    async with SessionLocal() as session:
        rows = (await session.execute(SEARCH_SQL, {"query": query, "n": n})).all()
    if not rows:
        print("no results")
        return
    for i, r in enumerate(rows, 1):
        snippet = " ".join(r.snippet.split())
        print(f"{i}. [{r.chunk_type}] {r.title}  (rank {r.rank:.3f})")
        print(f"   {r.raw_uri}")
        print(f"   {snippet}\n")


async def hybrid(query: str, n: int) -> None:
    from app.search import hybrid_search  # lazy: pulls the embedding model

    results = await hybrid_search(query, n)
    if not results:
        print("no results")
        return
    for i, r in enumerate(results, 1):
        snippet = " ".join(r["content"].split())[:200]
        print(f"{i}. [{r['chunk_type']}] {r['title']}  (matched: {r['matched']})")
        print(f"   {r['raw_uri']}")
        print(f"   {snippet}\n")


async def ask(query: str) -> None:
    from app.pipeline import answer  # lazy: pulls embedding + reranker models

    sources = []
    async for event in answer(query):
        if event["type"] == "meta":
            sources = event["sources"]
        elif event["type"] == "token":
            print(event["text"], end="", flush=True)
        elif event["type"] == "done":
            print("\n\nSources:")
            for s in sources:
                print(f"  [{s['n']}] [{s['chunk_type']}] {s['title']}  {s['raw_uri']}")
            lat = event["latencies"]
            print(
                f"\ntrace {event['trace_id']} | retrieve {lat['retrieve_ms']}ms"
                f" | rerank {lat['rerank_ms']}ms | generate {lat['generate_ms']}ms"
                f" | {event['tokens_in']}→{event['tokens_out']} tok"
                f" | ~${event['cost_usd']}"
            )


async def triage_cmd(trace_text: str) -> None:
    from app.triage import triage  # lazy: pulls embedding model

    async for event in triage(trace_text):
        if event["type"] == "meta":
            print(f"exception: {event['exception_type']}  @ {event['top_frame']}")
            if event["similar"]:
                print("similar past errors:")
                for i, e in enumerate(event["similar"], 1):
                    print(
                        f"  [E{i}] {e['exception_type']} (seen {e['occurrences']}x,"
                        f" similarity {e['score']})"
                    )
            else:
                print("no similar past errors")
            print("\n--- diagnosis ---")
        elif event["type"] == "token":
            print(event["text"], end="", flush=True)
        elif event["type"] == "done":
            lat = event["latencies"]
            print(
                f"\n\nerror {event['error_id'][:8]} | trace {event['trace_id']}"
                f" | similar {lat['similar_ms']}ms | notes {lat['notes_ms']}ms"
                f" | generate {lat['generate_ms']}ms"
            )


async def agent_cmd(task: str) -> None:
    from agent.react import run_agent

    result = await run_agent(task)
    print(f"\n[{result.steps} steps, {result.tokens_in}->{result.tokens_out} tok]")
    print(f"\n--- diagnosis ---\n{result.diagnosis}")
    print(f"\n--- proposed fix ---\n{result.fix}")

    if not result.finished:
        return
    # human-in-the-loop: nothing is written until the developer confirms
    if input("\nLưu diagnosis + fix vào resolutions? [y/N] ").strip().lower() != "y":
        print("không lưu.")
        return

    from app.models import Error, Resolution
    from ml.traces import normalize_trace

    norm = normalize_trace(task)
    async with SessionLocal() as session:
        err = Error(
            raw_trace=task,
            normalized_trace=norm["normalized"],
            exception_type=norm["exception_type"],
            top_frame=norm["top_frame"],
        )
        session.add(err)
        await session.flush()
        session.add(
            Resolution(
                error_id=err.id,
                diagnosis=result.diagnosis,
                fix_text=result.fix,
                confirmed_by_human=True,
            )
        )
        await session.commit()
        print(f"đã lưu resolution cho error {str(err.id)[:8]}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="devmem")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ingest = sub.add_parser("ingest", help="ingest .md files and/or a git repo")
    p_ingest.add_argument("path", type=Path)

    p_search = sub.add_parser("search", help="full-text search")
    p_search.add_argument("query")
    p_search.add_argument("-n", type=int, default=10, help="max results (default 10)")
    p_search.add_argument(
        "--hybrid", action="store_true", help="vector + FTS fused with RRF (loads bge-m3, slower)"
    )

    p_ask = sub.add_parser("ask", help="RAG answer with citations (retrieve + rerank + LLM)")
    p_ask.add_argument("query")

    p_triage = sub.add_parser("triage", help="diagnose a stack trace (file path, or - for stdin)")
    p_triage.add_argument("trace", help="path to a file containing the trace, or - for stdin")

    p_agent = sub.add_parser("agent", help="ReAct debugging agent with tools + human-in-the-loop")
    p_agent.add_argument(
        "task", help="path to a file with the trace/bug description, or - for stdin"
    )

    args = parser.parse_args()
    if args.cmd == "ingest":
        asyncio.run(ingest(args.path.resolve()))
    elif args.cmd == "ask":
        asyncio.run(ask(args.query))
    elif args.cmd == "triage":
        text_ = sys.stdin.read() if args.trace == "-" else Path(args.trace).read_text()
        asyncio.run(triage_cmd(text_))
    elif args.cmd == "agent":
        text_ = sys.stdin.read() if args.task == "-" else Path(args.task).read_text()
        asyncio.run(agent_cmd(text_))
    elif args.hybrid:
        asyncio.run(hybrid(args.query, args.n))
    else:
        asyncio.run(search(args.query, args.n))


if __name__ == "__main__":
    main()
