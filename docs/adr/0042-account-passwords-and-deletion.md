# ADR 0042: Profile, passwords, and deleting an account

- Status: accepted
- Date: 2026-12-24
- Related: blueprint §12.2, §16.1, §16.9, PREF-05, AUTH-05 to AUTH-07; task T-309;
  ADR 0040 (preferences), ADR 0029 (limits when Redis is down), ADR 0035 (ownership)

## Context

T-309 adds S11: name, preferences, travel history, password change, reset, and
deleting the account. Its check: a delete removes the user's data from every
collection. There is no mail provider.

## Decision

- **Change password** (`POST /auth/password/change`) needs the current password.
  - The refresh cookie's path (`/api/v1/auth`) covers this route, so the API can tell
    which sign-in is this browser's. That sign-in stays and every other one is
    revoked.
  - A wrong password is 400 `wrong_password`, not 401. The web client refreshes on a
    401, and a wrong password must not cause a refresh.
- **Reset by link** (`reset-request`, then `reset`).
  - The token is random, and only its hash is stored, in `password_resets`. A link
    works once (compare-and-set), for 30 minutes (TTL index). A new link replaces the
    old one. Using it revokes every sign-in.
  - A request is always 202, whatever the email. Requests are limited to 3 an hour per
    email, keyed by a hash of the email.
  - Development writes the link to the server log, as AUTH-06 allows. Production has no
    mailer, so it answers 503 `reset_unavailable` and never logs a link.
- **Password checks are limited** to 5 per user every 15 minutes (change and delete).
  If Redis is down they go on unchecked with a warning, as search does (ADR 0029).
  Argon2 still slows each guess.
- **Profile:** `GET`/`PUT /users/me/profile`, which changes the name only.
- **Delete** (`DELETE /users/me`, with the password).
  - One list in `app/modules/users/account_repository.py` names every collection: by
    `user_id`; by the user's job ids (`llm_calls`, `checkpoints`,
    `checkpoint_writes`); or shared, with a reason (`cache`, `destinations`).
  - A unit test fails when a collection the app creates is missing from the list. The
    integration test seeds every collection for two users against MongoDB, deletes
    one, and searches them all.
  - The data goes first and the user last. If a step fails, the account remains and
    deleting again finishes the job.
  - The request is refused with 409 `job_running` while a plan is being made, because
    the worker would write after the delete. If a job starts in the same moment,
    anything it leaves expires with the TTLs of jobs, events and checkpoints (§16.9).
  - The response clears the refresh cookie. The web app then signs out and goes home:
    `signOut("/")` tells the guard where to go, instead of "log in and come back".
- **The demo** can do none of this: 403 `demo_read_only`, and S11 shows the read-only
  page.

## Consequences

- Each new collection (conversations, feedback, signals in M4) must join the list, or
  the test fails.
- Real reset emails need a mail provider and a setting. Until then, production users
  must ask the operator.
