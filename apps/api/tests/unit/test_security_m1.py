"""T-135: §16.10's M1 security tests, and where each one lives (NFR-003).

§16.10 lists five checks for M1. Each is proved by the tests named here, in the
modules that own the code they test. This test fails if any of them is renamed or
removed, so the list stays true. The integration tests run in CI, against MongoDB
and Redis (`pytest -m integration`).
"""

import importlib

import pytest

SECTION_16_10 = {
    "cross-user access returns 404 on every user-owned endpoint": [
        "tests.unit.test_route_inventory:test_every_operation_is_listed_once",
        "tests.unit.test_route_inventory:test_every_operation_naming_a_resource_is_owned",
        "tests.unit.test_route_inventory:test_everything_but_public_is_401_without_a_token",
        "tests.integration.test_cross_user_mongodb:test_another_users_resource_answers_as_a_missing_one",
        "tests.integration.test_cross_user_mongodb:test_another_users_writes_change_nothing",
        "tests.integration.test_cross_user_mongodb:test_another_users_lists_leave_her_trip_out",
        "tests.integration.test_ownership_mongodb:test_owned_and_owner_filters",
    ],
    "refresh reuse revokes the family": [
        "tests.unit.test_sessions:test_reusing_a_rotated_token_revokes_the_whole_family",
        "tests.unit.test_sessions:test_reuse_in_one_family_does_not_touch_another_sign_in",
        "tests.integration.test_sessions_mongodb:test_rotation_then_reuse_revokes_the_family_then_logout",
    ],
    "CORS rejects unknown origins": [
        "tests.unit.test_cors:test_an_unknown_origin_gets_no_cors_headers",
        "tests.unit.test_cors:test_an_unknown_origins_preflight_is_refused",
        "tests.unit.test_cors:test_web_origins_must_be_exact_origins",
        "tests.unit.test_cors:test_the_web_origin_may_call_with_credentials",
    ],
    "LLM payload allowlist": [
        "tests.unit.test_planning_planner:test_every_request_carries_exactly_the_allowlisted_fields",
        "tests.unit.test_planning_planner:test_no_personal_data_reaches_the_model",
        "tests.unit.test_planning_revisions:test_a_missing_day_is_replanned_alone",
    ],
    "injection strings in OSM names do not change output beyond validation": [
        "tests.unit.test_injection_osm_names:test_an_injected_name_is_one_line_inside_one_field",
        "tests.unit.test_injection_osm_names:test_the_request_is_otherwise_the_one_ordinary_names_make",
        "tests.unit.test_injection_osm_names:test_the_saved_plan_differs_only_in_the_names",
        "tests.unit.test_injection_osm_names:test_a_place_the_name_asks_for_is_refused",
        "tests.unit.test_injection_osm_names:test_a_why_line_the_name_asks_for_is_replaced",
        "tests.unit.test_planning_planner:test_an_injection_in_the_notes_cannot_add_a_place",
    ],
}


@pytest.mark.parametrize("check", sorted(SECTION_16_10))
def test_each_m1_check_has_its_tests(check: str) -> None:
    for ref in SECTION_16_10[check]:
        module, name = ref.split(":")
        assert callable(getattr(importlib.import_module(module), name, None)), f"missing: {ref}"
