"""Async MongoDB connection and startup indexes (T-004).

Uses PyMongo's own async API (AsyncMongoClient); Motor is deprecated (blueprint A-11).

- connect_db() runs once at app startup: opens the client and creates indexes.
- get_db() is a FastAPI dependency that hands the database to routes and repositories.
- Repositories are the only layer that touches collections, and every query on a
  user-owned collection must filter by user_id (blueprint §12.1, CLAUDE.md).
"""

import logging
from typing import Annotated, Any

from fastapi import Depends, Request
from pymongo import AsyncMongoClient, IndexModel
from pymongo.asynchronous.database import AsyncDatabase

from app.core.config import Settings

logger = logging.getLogger(__name__)

Document = dict[str, Any]
Database = AsyncDatabase[Document]

# Each module's repository declares its collection's indexes; app/main.py collects
# them into one {collection: [IndexModel, ...]} map and passes it to ensure_indexes.
# (core never imports modules, so the registry lives in main, not here.)


def make_client(settings: Settings) -> AsyncMongoClient[Document]:
    """Creating the client does no I/O; it connects on first use."""
    return AsyncMongoClient(
        settings.mongodb_url,
        tz_aware=True,  # datetimes come back timezone-aware (UTC)
        serverSelectionTimeoutMS=settings.mongodb_timeout_ms,
        appname="travelmet-api",
    )


async def ensure_indexes(db: Database, indexes: dict[str, list[IndexModel]]) -> None:
    """Create every registered index. Safe to repeat: existing indexes are left alone."""
    for collection, models in indexes.items():
        if models:
            names = await db[collection].create_indexes(models)
            logger.info("indexes_ready", extra={"collection": collection, "indexes": names})


async def ping(db: Database) -> None:
    await db.command("ping")


def get_db(request: Request) -> Database:
    """FastAPI dependency; routes ask for it with the DbDep type below."""
    db: Database = request.app.state.db
    return db


# Use in a route signature:  async def handler(db: DbDep) -> ...
DbDep = Annotated[Database, Depends(get_db)]
