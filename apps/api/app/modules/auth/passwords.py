"""Password policy and argon2id hashing (blueprint §16, AUTH-01; ADR 0002).

Hashing is deliberately slow (~tens of ms, 64 MiB of memory) so stolen hashes are
expensive to crack. It is CPU-bound, so callers use the async wrappers, which run
it in a worker thread and keep the event loop free (like Node's async bcrypt.hash
instead of bcrypt.hashSync).
"""

import asyncio
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_LENGTH = 8
MAX_LENGTH = 128

# argon2-cffi defaults (RFC 9106 low-memory profile): argon2id, t=3, m=64 MiB, p=4.
# Above the OWASP minimum (m=19 MiB, t=2, p=1). Pinned here so a library upgrade
# cannot silently change them; old hashes keep verifying because the parameters
# are stored inside each hash.
_hasher = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=4)

_COMMON_FILE = Path(__file__).with_name("common_passwords.txt")


def _load_common() -> frozenset[str]:
    lines = _COMMON_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(
        line.strip().lower() for line in lines if line.strip() and not line.startswith("#")
    )


COMMON_PASSWORDS = _load_common()


def is_common(password: str) -> bool:
    return password.lower() in COMMON_PASSWORDS


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """True if the password matches. Used by login (T-102)."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password_hash: str, password: str) -> bool:
    return await asyncio.to_thread(verify_password, password_hash, password)
