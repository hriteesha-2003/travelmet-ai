"""Password hashing and the common-password list (§16, ADR 0002)."""

from argon2 import extract_parameters

from app.modules.auth.passwords import (
    COMMON_PASSWORDS,
    MIN_LENGTH,
    hash_password,
    is_common,
    verify_password,
)


def test_hash_is_argon2id_with_pinned_parameters() -> None:
    password_hash = hash_password("correct horse battery")

    assert password_hash.startswith("$argon2id$")
    params = extract_parameters(password_hash)
    assert (params.time_cost, params.memory_cost, params.parallelism) == (3, 65536, 4)


def test_same_password_hashes_differently_each_time() -> None:
    # A random salt per hash: identical passwords do not produce identical hashes.
    assert hash_password("correct horse battery") != hash_password("correct horse battery")


def test_verify_accepts_right_and_rejects_wrong_password() -> None:
    password_hash = hash_password("correct horse battery")

    assert verify_password(password_hash, "correct horse battery")
    assert not verify_password(password_hash, "Correct horse battery")


def test_verify_returns_false_for_a_corrupt_hash() -> None:
    assert not verify_password("not-a-hash", "anything")


def test_common_check_ignores_case() -> None:
    assert is_common("Password123")
    assert not is_common("a much less common passphrase")


def test_common_list_only_holds_passwords_long_enough_to_matter() -> None:
    assert COMMON_PASSWORDS
    assert all(len(p) >= MIN_LENGTH for p in COMMON_PASSWORDS)
