"""T-412: §16.10's M2 security checks, and where each one lives (AC-15).

As in test_security_m1 (T-135), each check is proved by the tests and CI steps named
here, in the modules that own the code they test. This fails if one is renamed or
removed, so the list stays true. The task adds CORS to §16.10's list.
"""

import importlib
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]  # no stubs, as in dataset.py

ROOT = Path(__file__).parents[4]

PYTHON_TESTS: dict[str, list[str]] = {
    "dependency audit": [],
    "security headers check": [
        "tests.unit.test_security_headers:test_api_answers_carry_every_header",
        "tests.unit.test_security_headers:test_an_unexpected_error_carries_them_too",
        "tests.unit.test_security_headers:test_a_cors_preflight_carries_them",
    ],
    "log scrub test": [
        "tests.unit.test_log_scrub:test_a_trips_notes_and_the_token_reach_no_record",
        "tests.unit.test_log_scrub:test_a_crash_that_echoes_a_note_writes_no_note_text",
        "tests.unit.test_log_scrub:test_secret_named_fields_are_never_written",
        "tests.unit.test_log_scrub:test_emails_and_tokens_are_masked_wherever_they_appear",
        "tests.unit.test_register:test_logs_contain_neither_email_nor_password",
        "tests.unit.test_sessions:test_logs_never_contain_tokens_emails_or_passwords",
        "tests.unit.test_llm:test_failed_attempts_log_no_prompt_or_key",
    ],
    "rate-limit tests": [
        "tests.unit.test_generation_api:test_sixth_generation_in_an_hour_is_429_with_retry_after",
        "tests.unit.test_generation_api:test_the_limit_is_per_user",
        "tests.unit.test_generation_api:test_the_daily_cap_counts_every_user_and_says_when",
        "tests.unit.test_generation_api:test_a_cap_of_zero_switches_planning_off",
        "tests.unit.test_destinations:test_the_61st_search_in_a_minute_is_429_with_retry_after",
        "tests.unit.test_destinations:test_the_limit_is_per_user",
        "tests.unit.test_rate_limit:test_memory_limiter_slides",
        "tests.integration.test_queue_redis:test_redis_rate_limiter_slides",
        "tests.integration.test_queue_redis:test_search_limit_answers_429_from_real_redis",
    ],
    "demo role cannot write": [
        "tests.unit.test_route_inventory:test_every_write_has_a_test_that_the_demo_cannot_make_it",
        "tests.unit.test_trips:test_the_demo_reads_its_trips_but_cannot_create_one",
        "tests.unit.test_generation_api:test_the_demo_cannot_start_a_generation",
        "tests.unit.test_review_api:test_the_demo_cannot_review",
        "tests.unit.test_sessions:test_the_demo_account_has_no_password_sign_in",
    ],
    "CORS": [
        "tests.unit.test_cors:test_an_unknown_origin_gets_no_cors_headers",
        "tests.unit.test_cors:test_an_unknown_origins_preflight_is_refused",
        "tests.unit.test_cors:test_web_origins_must_be_exact_origins",
        "tests.unit.test_cors:test_production_refuses_plain_http_web_origins",
        "tests.unit.test_cors:test_production_refuses_an_insecure_cookie",
    ],
}

# Tests in apps/web, by file and title.
WEB_TESTS: dict[str, list[tuple[str, str]]] = {
    "security headers check": [
        ("src/app/security-headers.test.ts", "include the three §16.7 asks for"),
        (
            "src/app/security-headers.test.ts",
            "allow the app, the map tiles, Commons photos (T-207) and nothing else",
        ),
        ("src/app/security-headers.test.ts", "are sent wherever nginx serves the app's files"),
    ],
}

# CI steps, by job and the command they run.
CI_STEPS: dict[str, list[tuple[str, str]]] = {
    "dependency audit": [
        ("api", "pip-audit --skip-editable"),
        ("web", "npm audit --omit=dev --audit-level=low"),
        ("web", "npm audit --audit-level=high"),
    ],
    "security headers check": [
        ("web", "npm run check:layout"),
        ("web-image", "node apps/web/scripts/check-headers.mjs http://127.0.0.1:8080"),
    ],
}

CHECKS = sorted(PYTHON_TESTS)


def ci_commands(job: str) -> list[str]:
    workflow: dict[str, Any] = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    return [step.get("run", "") for step in workflow["jobs"][job]["steps"]]


def test_the_list_covers_the_task() -> None:
    assert set(PYTHON_TESTS) >= set(WEB_TESTS) | set(CI_STEPS)
    for check in CHECKS:
        assert PYTHON_TESTS[check] or WEB_TESTS.get(check) or CI_STEPS.get(check), check


@pytest.mark.parametrize("check", CHECKS)
def test_each_m2_check_has_its_tests(check: str) -> None:
    for ref in PYTHON_TESTS[check]:
        module, name = ref.split(":")
        assert callable(getattr(importlib.import_module(module), name, None)), f"missing: {ref}"
    for path, title in WEB_TESTS.get(check, []):
        assert f'it("{title}"' in (ROOT / "apps/web" / path).read_text(), f"missing: {title}"


@pytest.mark.parametrize("check", sorted(CI_STEPS))
def test_each_m2_check_runs_in_ci(check: str) -> None:
    for job, command in CI_STEPS[check]:
        assert any(command in run for run in ci_commands(job)), f"{job}: {command}"
