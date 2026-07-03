"""Async SQLAlchemy engine/session setup and schema initialization."""

import asyncio
import logging

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .config import settings

logger = logging.getLogger(__name__)

engine = create_async_engine(settings.database_url)

# expire_on_commit=False so ORM objects stay usable after commit without
# triggering implicit (lazy) refreshes, which are unsafe under asyncio.
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def init_db() -> None:
    """Create tables if they don't exist, retrying while Postgres boots.

    docker compose starts the db and backend together; even with a compose
    healthcheck it's cheap insurance to tolerate a not-yet-ready database.
    """
    # Import models so their tables are registered on Base.metadata before
    # create_all runs (the import is for its side effect only).
    from . import models  # noqa: F401

    max_attempts = 30
    for attempt in range(1, max_attempts + 1):
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            logger.info("Database schema ready (attempt %d)", attempt)
            return
        except Exception as exc:
            logger.warning(
                "Database not ready (attempt %d/%d): %s", attempt, max_attempts, exc
            )
            if attempt == max_attempts:
                raise
            await asyncio.sleep(1)
