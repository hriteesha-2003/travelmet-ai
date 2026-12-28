"""Every API operation, by who may call it and what it reaches (§16.2, §16.10, T-135).

tests/unit/test_route_inventory.py keeps this in step with the app: a new route fails
it until it is listed here. tests/integration/test_cross_user_mongodb.py then calls
every OWNED operation as another user, against MongoDB.
"""

Operation = tuple[str, str]  # (method, path template) as in the OpenAPI document

API = "/api/v1"

# No sign-in. refresh and logout use the refresh cookie and the CSRF check instead.
PUBLIC: frozenset[Operation] = frozenset(
    {
        ("GET", f"{API}/health"),
        ("POST", f"{API}/auth/register"),
        ("POST", f"{API}/auth/login"),
        ("POST", f"{API}/auth/demo"),
        ("POST", f"{API}/auth/refresh"),
        ("POST", f"{API}/auth/logout"),
        ("POST", f"{API}/auth/password/reset-request"),  # same answer for any email
        ("POST", f"{API}/auth/password/reset"),  # the link's single-use token instead
        ("GET", f"{API}/trips/limits"),  # T-215: the trip rules, the same for everyone
        ("GET", f"{API}/shared/{{token}}"),  # T-408: the link's 256-bit token instead
        ("GET", f"{API}/destinations/featured"),  # ADR 0073: the landing page's cities
    }
)

# Signed in, about the caller only or about no one: no resource id in the path.
SIGNED_IN: frozenset[Operation] = frozenset(
    {
        ("GET", f"{API}/auth/me"),
        ("GET", f"{API}/destinations/search"),
        ("GET", f"{API}/destinations/supported"),
        ("GET", f"{API}/destinations/coverage"),
        ("GET", f"{API}/destinations/cheapest-plan"),
        ("POST", f"{API}/trips"),  # creates a trip owned by the caller
        ("GET", f"{API}/users/me/preferences"),
        ("PUT", f"{API}/users/me/preferences"),
        ("POST", f"{API}/auth/password/change"),
        ("GET", f"{API}/users/me/profile"),
        ("PUT", f"{API}/users/me/profile"),
        ("DELETE", f"{API}/users/me"),
        # T-306: the caller's own ratings. What a rating names is in the body; another
        # user's stop, plan or reply answers as a missing one (tests/unit/test_feedback.py,
        # tests/integration/test_cross_user_mongodb.py).
        ("POST", f"{API}/feedback"),
        ("GET", f"{API}/feedback"),
        ("GET", f"{API}/users/me/signals"),  # T-308
        ("DELETE", f"{API}/users/me/signals"),
    }
)

# Lists of the caller's own resources.
OWNER_LISTS: frozenset[Operation] = frozenset({("GET", f"{API}/trips")})

# One user-owned resource, named in the path. Another user's must answer exactly as a
# missing one does: 404, never 403 (§12.1, AUTH-04).
OWNED: frozenset[Operation] = frozenset(
    {
        ("GET", f"{API}/trips/{{trip_id}}"),
        ("POST", f"{API}/trips/{{trip_id}}/generate"),
        ("GET", f"{API}/trips/{{trip_id}}/versions"),
        ("GET", f"{API}/jobs/{{job_id}}"),
        ("GET", f"{API}/jobs/{{job_id}}/events"),
        ("GET", f"{API}/jobs/{{job_id}}/llm-calls"),
        ("GET", f"{API}/versions/{{version_id}}"),
        ("POST", f"{API}/versions/{{version_id}}/review"),
        ("PATCH", f"{API}/versions/{{version_id}}/activities/{{activity_id}}"),
        ("GET", f"{API}/trips/{{trip_id}}/candidates"),
        ("POST", f"{API}/trips/{{trip_id}}/regenerate"),
        ("POST", f"{API}/jobs/{{job_id}}/cancel"),
        ("POST", f"{API}/versions/{{version_id}}/restore"),
        ("PATCH", f"{API}/trips/{{trip_id}}"),
        ("DELETE", f"{API}/trips/{{trip_id}}"),
        ("GET", f"{API}/trips/{{trip_id}}/assistant/messages"),  # T-301
        ("POST", f"{API}/trips/{{trip_id}}/assistant/messages"),  # T-303
        ("POST", f"{API}/trips/{{trip_id}}/assistant/proposals/{{proposal_id}}/apply"),  # T-304
        ("POST", f"{API}/trips/{{trip_id}}/share"),  # T-408
        ("GET", f"{API}/trips/{{trip_id}}/share"),
        ("DELETE", f"{API}/trips/{{trip_id}}/share"),
        ("GET", f"{API}/versions/{{version_id}}/export.ics"),
    }
)

# A request body each OWNED write accepts, so it gets past validation to the lookup.
BODIES: dict[Operation, dict[str, object]] = {
    ("POST", f"{API}/versions/{{version_id}}/review"): {"decision": "approve"},
    ("PATCH", f"{API}/versions/{{version_id}}/activities/{{activity_id}}"): {
        "action": "remove",
        "revision": 0,
    },
    ("POST", f"{API}/trips/{{trip_id}}/regenerate"): {"scope": "day", "target": 1},
    ("PATCH", f"{API}/trips/{{trip_id}}"): {"days": 4},
    ("POST", f"{API}/trips/{{trip_id}}/assistant/messages"): {"text": "Is it open on Monday?"},
}

# The query an OWNED operation needs, with the same {placeholders} as paths.
QUERIES: dict[Operation, dict[str, str]] = {
    ("GET", f"{API}/trips/{{trip_id}}/candidates"): {"near": "{activity_id}"},
}

ALL: frozenset[Operation] = PUBLIC | SIGNED_IN | OWNER_LISTS | OWNED

# Every write a signed-in caller can make, and the test that proves the demo account
# can't make it: 403 `demo_read_only`, and nothing stored or queued (§16.2, T-412).
# tests/unit/test_route_inventory.py fails when a write is added without one.
DEMO_REFUSED: dict[Operation, str] = {
    ("POST", f"{API}/trips"): (
        "tests.unit.test_trips:test_the_demo_reads_its_trips_but_cannot_create_one"
    ),
    ("POST", f"{API}/trips/{{trip_id}}/generate"): (
        "tests.unit.test_generation_api:test_the_demo_cannot_start_a_generation"
    ),
    ("POST", f"{API}/versions/{{version_id}}/review"): (
        "tests.unit.test_review_api:test_the_demo_cannot_review"
    ),
    ("PATCH", f"{API}/versions/{{version_id}}/activities/{{activity_id}}"): (
        "tests.unit.test_activity_edits:test_the_demo_cannot_edit_an_activity"
    ),
    ("POST", f"{API}/trips/{{trip_id}}/regenerate"): (
        "tests.unit.test_generation_api:test_the_demo_cannot_regenerate"
    ),
    ("POST", f"{API}/jobs/{{job_id}}/cancel"): (
        "tests.unit.test_generation_api:test_the_demo_cannot_cancel_a_job"
    ),
    ("POST", f"{API}/versions/{{version_id}}/restore"): (
        "tests.unit.test_version_history:test_the_demo_cannot_restore"
    ),
    (
        "PATCH",
        f"{API}/trips/{{trip_id}}",
    ): "tests.unit.test_trip_edit:test_the_demo_cannot_edit_a_trip",
    ("DELETE", f"{API}/trips/{{trip_id}}"): (
        "tests.unit.test_trip_edit:test_the_demo_cannot_delete_a_trip"
    ),
    ("PUT", f"{API}/users/me/preferences"): (
        "tests.unit.test_preferences:test_the_demo_cannot_save_preferences"
    ),
    ("POST", f"{API}/auth/password/change"): (
        "tests.unit.test_account:test_the_demo_cannot_change_its_password"
    ),
    ("PUT", f"{API}/users/me/profile"): (
        "tests.unit.test_account:test_the_demo_cannot_rename_itself"
    ),
    ("DELETE", f"{API}/users/me"): "tests.unit.test_account:test_the_demo_cannot_be_deleted",
    ("POST", f"{API}/trips/{{trip_id}}/assistant/messages"): (
        "tests.unit.test_assistant_chat:test_the_demo_cannot_ask_the_assistant"
    ),
    ("POST", f"{API}/trips/{{trip_id}}/assistant/proposals/{{proposal_id}}/apply"): (
        "tests.unit.test_assistant_proposals:test_the_demo_cannot_apply_a_proposal"
    ),
    ("POST", f"{API}/feedback"): "tests.unit.test_feedback:test_the_demo_cannot_rate",
    ("DELETE", f"{API}/users/me/signals"): (
        "tests.unit.test_learned:test_the_demo_cannot_clear_what_was_learned"
    ),
    ("POST", f"{API}/trips/{{trip_id}}/share"): (
        "tests.unit.test_sharing:test_the_demo_cannot_share"
    ),
    ("DELETE", f"{API}/trips/{{trip_id}}/share"): (
        "tests.unit.test_sharing:test_the_demo_cannot_stop_sharing"
    ),
}
