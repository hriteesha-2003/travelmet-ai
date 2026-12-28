# ADR 0025: M1 security tests, a route inventory, and CORS for the web origins

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §12.1, §16.2, §16.5, §16.6, §16.7, §16.10, NFR-003, AUTH-04,
  AUTH-09, PLAN-16; task T-135; ADRs 0003 (sessions), 0013 (planning graph)

## Context

§16.10 sets five security checks for M1:
1. cross-user access returns 404 on every user-owned endpoint;
2. refresh reuse revokes the family;
3. CORS rejects unknown origins;
4. the LLM payload allowlist holds;
5. injection strings in OSM names don't change the output beyond validation.

The T-135 check is "all pass in CI".

Three of them were already tested where their code lives: reuse (unit and MongoDB),
the allowlist (answer, repair and revision requests), and injection through notes.
Cross-user 404s were tested endpoint by endpoint, against fakes, so the list of
endpoints was only as complete as whoever wrote each test remembered. CORS had no
test, and no middleware: the web app reaches the API on its own origin (Vite's proxy,
nginx), so browsers got no CORS headers for any origin. §16.7 says CORS "allows only
the configured web origin(s), with credentials; no wildcard".

## Decision

- **A route inventory.** `tests/security/inventory.py` puts every operation in one
  group: public, signed in, owner lists, or owned (it names a user-owned resource).
  `test_route_inventory.py` compares it with the app's OpenAPI document. An unlisted
  or stale operation fails it. Every operation with an `{…_id}` must be owned.
  Everything that isn't public must declare the bearer token and answer 401 without
  one.
- **Cross-user, end to end.** `tests/integration/test_cross_user_mongodb.py` runs
  the real app, services and repositories on MongoDB. It calls every owned
  operation as another user. Each answer must equal the one for a missing id and for
  a malformed id, the same status and the same error, so nothing confirms the
  resource exists. The stranger's writes must change no document and queue no job,
  and their lists must leave the trip out. The owner's reads of the same ids answer
  200, so each 404 is about the owner.
- **CORS from the settings.** Starlette's `CORSMiddleware`, from FastAPI, adds no
  dependency. It allows the `WEB_ORIGINS` list (also used by the CSRF check), with
  credentials, `GET` and `POST`, and the app's own request headers, and exposes
  `X-Request-ID`. Settings refuse an entry that isn't an exact origin: `*`, a path, a
  trailing slash, a missing scheme. An unknown origin gets no
  `Access-Control-Allow-Origin`, and its preflight is refused.
- **Injection in OSM names**, through the real planning graph with a fake model:
  - The name reaches the model as data. It's one line, capped at 100 characters,
    in one JSON field, and the rest of the request equals the one ordinary names
    make.
  - The saved plan differs from the ordinary-names plan only in the names. Issue
    messages are compared by their code-written text up to the first name: the
    300-character cap can cut a long name's list short, and that is validation.
  - A model that obeys an injected name gains nothing. A place that isn't a
    candidate is refused, and a why line with a link or a price is replaced by the
    template.
- `tests/unit/test_security_m1.py` maps each §16.10 check to the tests that prove
  it, and fails if one disappears.

## Consequences

- With `WEB_ORIGINS` set to the web app's origin, a web app hosted on its own domain
  (T-409) works with credentials. The same-origin setup is unchanged. Every
  configured origin can now read API responses cross-origin, so production must list
  only the real web origin. The defaults are the two local dev servers.
- A new endpoint must be added to the inventory. If it is owned, the cross-user test
  covers it with no new code. A write that takes a body needs one sample body in
  `BODIES`.
- The cross-user and MongoDB tests run only in CI; locally, `pytest -m "not
  integration"` runs the rest.
