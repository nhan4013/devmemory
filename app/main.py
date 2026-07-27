import json
from typing import Annotated

import sentry_sdk
from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.db import get_session
from app.settings import settings

if settings.sentry_dsn:
    sentry_sdk.init(dsn=settings.sentry_dsn, traces_sample_rate=1.0)

app = FastAPI(title="DevMemory")


@app.get("/health")
async def health(session: Annotated[AsyncSession, Depends(get_session)]) -> dict:
    await session.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/query")
async def query(q: str) -> EventSourceResponse:
    """RAG answer streamed as SSE: meta (sources) -> token* -> done (trace/cost)."""
    from app.pipeline import answer  # lazy: pulls embedding + reranker models

    async def gen():
        async for event in answer(q):
            yield {"event": event.pop("type"), "data": json.dumps(event, ensure_ascii=False)}

    return EventSourceResponse(gen())  # sse-starlette pings every 15s (proxy keep-alive)
