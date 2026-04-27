from __future__ import annotations

import os
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

DATABASE_URL = os.environ.get("ASYNC_DATABASE_URL")

engine = (
    create_async_engine(DATABASE_URL, echo=False, pool_pre_ping=True)
    if DATABASE_URL
    else None
)
SessionLocal = (
    async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    if engine
    else None
)


async def get_session() -> AsyncIterator[AsyncSession]:
    if SessionLocal is None:
        raise RuntimeError("Database is not configured (ASYNC_DATABASE_URL missing)")
    async with SessionLocal() as session:
        yield session
