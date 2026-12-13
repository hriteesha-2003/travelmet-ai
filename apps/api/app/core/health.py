"""Health endpoint: the API is up and can reach MongoDB."""

import logging

from fastapi import APIRouter
from pydantic import BaseModel
from pymongo.errors import PyMongoError

from app.core.db import DbDep, ping
from app.core.errors import AppError

router = APIRouter(tags=["platform"])
logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    status: str
    database: str


@router.get("/health")
async def health(db: DbDep) -> HealthResponse:
    try:
        await ping(db)
    except PyMongoError:
        logger.warning("health_database_unreachable", exc_info=True)
        # Blueprint §17: database unavailable -> 503 service_unavailable.
        raise AppError(503, "service_unavailable", "Service temporarily unavailable.") from None
    return HealthResponse(status="ok", database="ok")
