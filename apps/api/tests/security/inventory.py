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
    }
)

# Signed in, about the caller only or about no one: no resource id in the path.
SIGNED_IN: frozenset[Operation] = frozenset(
    {
        ("GET", f"{API}/auth/me"),
        ("GET", f"{API}/destinations/search"),
        ("GET", f"{API}/destinations/supported"),
        ("GET", f"{API}/destinations/coverage"),
        ("POST", f"{API}/trips"),  # creates a trip owned by the caller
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
    }
)

# A request body each OWNED write accepts, so it gets past validation to the lookup.
BODIES: dict[Operation, dict[str, object]] = {
    ("POST", f"{API}/versions/{{version_id}}/review"): {"decision": "approve"},
}

ALL: frozenset[Operation] = PUBLIC | SIGNED_IN | OWNER_LISTS | OWNED
