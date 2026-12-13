"""Access and refresh token rules (§16.1, ADR 0003)."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.modules.auth.tokens import (
    AUDIENCE,
    ISSUER,
    InvalidAccessToken,
    create_access_token,
    decode_access_token,
    hash_refresh_token,
    new_refresh_token,
)

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("k" * 64))


def make(now: datetime | None = None) -> str:
    return create_access_token(
        user_id="u1", role="user", settings=SETTINGS, now=now or datetime.now(UTC)
    )


def test_round_trip_carries_the_spec_claims() -> None:
    token = make()

    claims = decode_access_token(token, SETTINGS)
    raw = jwt.decode(token, options={"verify_signature": False})

    assert (claims.user_id, claims.role) == ("u1", "user")
    assert {"sub", "iat", "exp", "jti", "role"} <= raw.keys()
    assert raw["exp"] - raw["iat"] == 15 * 60
    assert jwt.get_unverified_header(token)["alg"] == "HS256"


def test_each_token_has_a_unique_jti() -> None:
    a = jwt.decode(make(), options={"verify_signature": False})
    b = jwt.decode(make(), options={"verify_signature": False})
    assert a["jti"] != b["jti"]


def test_expired_token_is_rejected() -> None:
    issued_16_minutes_ago = datetime.now(UTC) - timedelta(minutes=16)

    with pytest.raises(InvalidAccessToken):
        decode_access_token(make(issued_16_minutes_ago), SETTINGS)


def test_token_signed_with_another_key_is_rejected() -> None:
    other = Settings(app_env="test", jwt_secret=SecretStr("x" * 48))
    with pytest.raises(InvalidAccessToken):
        decode_access_token(make(), other)


def test_tampered_payload_is_rejected() -> None:
    header, payload, signature = make().split(".")
    forged = jwt.encode({"sub": "admin"}, "w" * 64, algorithm="HS256").split(".")[1]
    with pytest.raises(InvalidAccessToken):
        decode_access_token(f"{header}.{forged}.{signature}", SETTINGS)


def test_unsigned_alg_none_token_is_rejected() -> None:
    now = datetime.now(UTC)
    unsigned = jwt.encode(
        {
            "sub": "u1",
            "role": "user",
            "jti": "j",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "iss": ISSUER,
            "aud": AUDIENCE,
        },
        key=None,
        algorithm="none",
    )
    with pytest.raises(InvalidAccessToken):
        decode_access_token(unsigned, SETTINGS)


def test_other_hmac_algorithm_is_rejected_even_with_the_right_key() -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": "u1",
            "role": "user",
            "jti": "j",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "iss": ISSUER,
            "aud": AUDIENCE,
        },
        SETTINGS.jwt_key,
        algorithm="HS512",
    )
    with pytest.raises(InvalidAccessToken):
        decode_access_token(token, SETTINGS)


@pytest.mark.parametrize("missing", ["sub", "role", "jti", "exp", "iss", "aud"])
def test_token_missing_a_required_claim_is_rejected(missing: str) -> None:
    now = datetime.now(UTC)
    claims = {
        "sub": "u1",
        "role": "user",
        "jti": "j",
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "iss": ISSUER,
        "aud": AUDIENCE,
    }
    del claims[missing]
    token = jwt.encode(claims, SETTINGS.jwt_key, algorithm="HS256")
    with pytest.raises(InvalidAccessToken):
        decode_access_token(token, SETTINGS)


def test_unknown_role_is_rejected() -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": "u1",
            "role": "admin",
            "jti": "j",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "iss": ISSUER,
            "aud": AUDIENCE,
        },
        SETTINGS.jwt_key,
        algorithm="HS256",
    )
    with pytest.raises(InvalidAccessToken):
        decode_access_token(token, SETTINGS)


def test_refresh_tokens_are_256_bit_random_and_stored_only_as_sha256() -> None:
    a, b = new_refresh_token(), new_refresh_token()

    assert a != b
    assert len(a) == 43  # 32 bytes, URL-safe base64 without padding
    assert len(hash_refresh_token(a)) == 64
    assert hash_refresh_token(a) == hash_refresh_token(a)
    assert hash_refresh_token(a) != a


def test_production_refuses_to_start_without_a_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET must be set"):
        Settings(app_env="production", jwt_secret=None)


def test_short_jwt_secret_is_refused() -> None:
    with pytest.raises(ValidationError, match="at least 32 bytes"):
        Settings(app_env="test", jwt_secret=SecretStr("too-short"))


def test_development_without_a_secret_gets_a_random_one() -> None:
    a = Settings(app_env="development", jwt_secret=None)
    b = Settings(app_env="development", jwt_secret=None)
    assert len(a.jwt_key) >= 32
    assert a.jwt_key != b.jwt_key


def test_empty_jwt_secret_counts_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "")
    assert len(Settings(app_env="development").jwt_key) >= 32
    with pytest.raises(ValidationError, match="JWT_SECRET must be set"):
        Settings(app_env="production")
