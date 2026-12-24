# ADR 0035: Ownership in every repository query; 404 for others' resources

- Status: accepted (built in T-103; recorded here in T-410)
- Date: 2026-12-24
- Related: blueprint §7, §11, §12.1, §16.2, D-20; AUTH-04; tasks T-103, T-135, T-410;
  ADR 0025 (security tests)

## Context

An ownership check written in each route will be forgotten in one of them. D-20 puts
it where it can't be skipped: the query itself.

## Decision

- **Every user-owned document carries `user_id`.** Every repository read, update and
  delete takes `user_id` and filters on it. The trips, itinerary and jobs repositories
  build that filter with `owned_filter` (`app/core/ownership.py`). Nothing looks a
  resource up by id alone.
- **"Doesn't exist" and "isn't yours" are the same answer.** The repository returns
  nothing, and the service raises `not_found(...)`, a `404`. A `403` would tell a
  stranger the id exists. A malformed id is also just not found.

## Consequences

- A route can't leak another user's data by forgetting a check: there's no
  unfiltered query for it to call.
- Tests cover it at each level:
  - a unit test that another user's resource is `404`, not `403`;
  - integration tests against MongoDB, where another user's reads, writes and lists
    find nothing and change nothing;
  - the route inventory (ADR 0025), which makes every new route declare how it is
    protected.
- New user-owned collections (P1: conversations, feedback) follow the same rule.
