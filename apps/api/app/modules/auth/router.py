"""HTTP routes for auth (§12.2). Thin: parse input, call the service, return output."""

from fastapi import APIRouter, status

from app.modules.auth import service
from app.modules.auth.repository import UserRepoDep
from app.modules.auth.schemas import RegisterRequest, UserPublic

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, repo: UserRepoDep) -> UserPublic:
    """Create an account (AUTH-01). 409 `email_taken` if the email is already registered."""
    return await service.register(repo, body)
