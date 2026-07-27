from typing import Annotated

import sentry_sdk
from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.settings import settings

if settings.sentry_dsn:
    sentry_sdk.init(dsn=settings.sentry_dsn, traces_sample_rate=1.0)

app = FastAPI(title="DevMemory")


@app.get("/health")
async def health(session: Annotated[AsyncSession, Depends(get_session)]) -> dict:
    await session.execute(text("SELECT 1"))
    return {"status": "ok"}
