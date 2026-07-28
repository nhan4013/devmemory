"""Lessons — the part that is actually learning rather than indexing.

Indexing more material makes retrieval broader. A lesson is different: a short,
general conclusion ("a lock TTL must outlast the job, and unlock must check
ownership") that gets injected into later answers, so the same mistake is not
re-derived from scratch.

Two rules keep this from degrading into self-generated noise:
  * nothing is stored until a human confirms it — an unconfirmed lesson is
    invisible to retrieval;
  * lessons are superseded, never edited in place, so a wrong lesson can be
    traced and retired instead of silently vanishing.
"""

import uuid

from openai import AsyncOpenAI
from sqlalchemy import text

from app.db import SessionLocal
from app.settings import settings

MAX_LESSONS_IN_CONTEXT = 5

PROPOSE_PROMPT = """\
You just finished debugging. Write ONE lesson worth remembering for next time.

Rules:
- State the general rule, not this incident. "Redis lock TTL must exceed the job's
  worst-case duration, and the unlock must verify ownership" — not "the report job
  broke on 2026-07-28".
- One or two sentences. No preamble, no bullet points, no restating the task.
- If nothing here generalises beyond this one incident, reply exactly: NO LESSON
"""


async def propose(diagnosis: str, fix: str, model: str | None = None) -> str | None:
    """Ask the model to distil a durable rule. None when nothing generalises."""
    client = AsyncOpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key)
    try:
        resp = await client.chat.completions.create(
            model=model or settings.llm_model,
            temperature=0,
            messages=[
                {"role": "system", "content": PROPOSE_PROMPT},
                {"role": "user", "content": f"Diagnosis:\n{diagnosis}\n\nFix:\n{fix}"},
            ],
        )
    finally:
        await client.close()
    lesson = (resp.choices[0].message.content or "").strip()
    return None if not lesson or "NO LESSON" in lesson.upper() else lesson


async def save(lesson: str, *, scope: str | None = None, error_id: str | None = None) -> str:
    """Store a human-confirmed lesson. Only confirmed rows are ever retrieved."""
    async with SessionLocal() as session:
        row = (
            await session.execute(
                text("""
                    INSERT INTO lessons (id, text, scope, error_id, confirmed_by_human)
                    VALUES (:id, :text, :scope, :error_id, true)
                    RETURNING id::text
                """),
                {
                    "id": str(uuid.uuid4()),
                    "text": lesson,
                    "scope": scope,
                    "error_id": error_id,
                },
            )
        ).one()
        await session.commit()
    return row[0]


async def active(scope: str | None = None, limit: int = MAX_LESSONS_IN_CONTEXT) -> list[dict]:
    """Confirmed, non-superseded lessons — global ones plus this repo's.

    Ordered by least-used first so a lesson that has never been applied still gets
    a chance to prove itself instead of being crowded out by an early favourite.
    """
    async with SessionLocal() as session:
        rows = (
            await session.execute(
                text("""
                    SELECT id::text AS id, text, times_used
                    FROM lessons
                    WHERE confirmed_by_human
                      AND superseded_by IS NULL
                      AND (scope IS NULL OR scope = :scope)
                    ORDER BY times_used ASC, created_at DESC
                    LIMIT :limit
                """),
                {"scope": scope, "limit": limit},
            )
        ).all()
    return [{"id": r.id, "text": r.text, "times_used": r.times_used} for r in rows]


async def mark_used(lesson_ids: list[str]) -> None:
    """Count applications, so an unhelpful lesson is visible in the data."""
    if not lesson_ids:
        return
    async with SessionLocal() as session:
        await session.execute(
            text("UPDATE lessons SET times_used = times_used + 1 WHERE id::text = ANY(:ids)"),
            {"ids": lesson_ids},
        )
        await session.commit()


async def supersede(old_id: str, new_lesson: str, *, scope: str | None = None) -> str:
    """Replace a wrong lesson, keeping the old row for provenance."""
    new_id = await save(new_lesson, scope=scope)
    async with SessionLocal() as session:
        await session.execute(
            text("UPDATE lessons SET superseded_by = :new WHERE id::text = :old"),
            {"new": new_id, "old": old_id},
        )
        await session.commit()
    return new_id


def as_prompt_block(lessons: list[dict]) -> str:
    """Render for prompt injection; empty string when there is nothing to add."""
    if not lessons:
        return ""
    body = "\n".join(f"- {item['text']}" for item in lessons)
    return (
        "## Lessons learned previously (confirmed by the developer)\n"
        f"{body}\n"
        "Apply these where relevant; say so if one turns out not to apply.\n"
    )
