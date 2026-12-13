"""Access tokens (signed JWT) and refresh tokens (random, opaque). Blueprint §16.1.

Access token: HS256 JWT, 15 minutes, claims sub/iat/exp/jti/role (+ iss/aud, see
ADR 0003). The browser keeps it in memory only.

Refresh token: 256 random bits, sent to the browser once in an httpOnly cookie.
The server stores only its SHA-256 hash, so a database leak does not leak usable
tokens (like storing password hashes, but a fast hash is fine here because the
token is already random and unguessable).
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt

from app.core.config import Settings

ALGORITHM = "HS256"
ISSUER = "travelmet-api"
AUDIENCE = "travelmet-web"

Role = Literal["user", "demo"]


@dataclass(frozen=True)
class AccessClaims:
    user_id: str
    role: Role
    jti: str
    expires_at: datetime


class InvalidAccessToken(Exception):
    """Missing, malformed, wrongly signed or expired access token."""


def create_access_token(*, user_id: str, role: Role, settings: Settings, now: datetime) -> str:
    claims = {
        "sub": user_id,
        "role": role,
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + timedelta(seconds=settings.access_token_ttl_s),
        "iss": ISSUER,
        "aud": AUDIENCE,
    }
    return jwt.encode(claims, settings.jwt_key, algorithm=ALGORITHM)


def decode_access_token(token: str, settings: Settings) -> AccessClaims:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_key,
            # Explicit allow-list: never trust the token's own "alg" header (so no
            # "none", no algorithm switching).
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={"require": ["sub", "role", "jti", "iat", "exp", "iss", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidAccessToken from exc
    if claims["role"] not in ("user", "demo"):
        raise InvalidAccessToken
    return AccessClaims(
        user_id=claims["sub"],
        role=claims["role"],
        jti=claims["jti"],
        expires_at=datetime.fromtimestamp(claims["exp"], tz=UTC),
    )


def new_refresh_token() -> str:
    """256 bits of randomness, URL-safe (43 characters)."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
