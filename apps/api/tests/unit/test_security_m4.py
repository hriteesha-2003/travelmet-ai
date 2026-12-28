"""T-310: §16.10's M4 security checks, and where each one lives (§16.5).

As in test_security_m1 (T-135) and test_security_m2 (T-412), each check is proved by
the tests named here, in the modules that own the code they test. This fails if one
is renamed or removed, so the list stays true. §16.10 names the first two; the task's
check, "injected tool output cannot write or leak", adds the third.
"""

import importlib
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[4]

PYTHON_TESTS: dict[str, list[str]] = {
    "assistant tool results with injected instructions cannot trigger writes": [
        "tests.unit.test_injection_assistant:test_a_model_that_obeys_injected_tool_output_cannot_write",
        "tests.unit.test_injection_assistant:test_an_injected_change_cannot_carry_more_than_the_edit_functions_take",
        "tests.unit.test_assistant_proposals:test_the_model_cannot_write_text_into_the_plan",
        "tests.unit.test_assistant_proposals:test_a_stop_that_isnt_in_the_plan_is_repaired_once_then_dropped",
        "tests.unit.test_assistant_graph:test_a_lookup_can_only_name_this_trip",
        "tests.unit.test_assistant_worker:test_a_proposed_change_is_saved_on_the_reply_and_changes_nothing",
    ],
    "proposals still require Apply": [
        "tests.unit.test_assistant_proposals:test_apply_makes_a_new_version_exactly_as_the_same_edits_by_hand",
        "tests.unit.test_assistant_proposals:test_a_plan_changed_since_is_stale_and_nothing_is_made",
        "tests.unit.test_assistant_proposals:test_a_proposal_is_applied_once",
        "tests.unit.test_assistant_proposals:test_an_unknown_proposal_or_someone_elses_is_404",
        "tests.unit.test_assistant_proposals:test_someone_else_cannot_apply_it",
        "tests.unit.test_assistant_proposals:test_the_demo_cannot_apply_a_proposal",
        "tests.integration.test_cross_user_mongodb:test_another_users_writes_change_nothing",
    ],
    "injected tool output cannot leak": [
        "tests.unit.test_injection_assistant:test_injected_text_reaches_the_model_only_as_data",
        "tests.unit.test_injection_assistant:test_nothing_personal_reaches_the_model_to_leak",
        "tests.unit.test_assistant_graph:test_only_the_allowlist_reaches_the_model_and_the_traveller_is_scrubbed",
    ],
}

# Tests in apps/web, by file and title.
WEB_TESTS: dict[str, list[tuple[str, str]]] = {
    "injected tool output cannot leak": [
        (
            "src/features/assistant/AssistantPanel.test.tsx",
            "shows what the model and place names say as plain text, never as markup or links",
        ),
    ],
}

CHECKS = sorted(PYTHON_TESTS)


def test_the_list_covers_the_task() -> None:
    assert set(PYTHON_TESTS) >= set(WEB_TESTS)
    for check in CHECKS:
        assert PYTHON_TESTS[check], check


@pytest.mark.parametrize("check", CHECKS)
def test_each_m4_check_has_its_tests(check: str) -> None:
    for ref in PYTHON_TESTS[check]:
        module, name = ref.split(":")
        assert callable(getattr(importlib.import_module(module), name, None)), f"missing: {ref}"
    for path, title in WEB_TESTS.get(check, []):
        assert f'it("{title}"' in (ROOT / "apps/web" / path).read_text(), f"missing: {title}"
