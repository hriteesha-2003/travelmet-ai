# Security checks

What protects the app, where each protection is tested, and what to do when a check
fails. The rules are in the blueprint, §16. The tests come from T-135 (M1), T-412
(M2), T-310 (M4) and T-408 (M5). ADR 0039 explains the choices made in T-412, and ADR
0065 those for share links.

## What is tested

| Check | Where |
| --- | --- |
| Another user's resource answers 404, on every user-owned route | `tests/security/inventory.py` lists every route. The cross-user tests run against MongoDB in CI. A rating names its target in the body, not the path: `test_feedback.py`, and a cross-user test of its own |
| Reusing a refresh token ends the whole session | `test_sessions.py`, and against MongoDB |
| CORS accepts only `WEB_ORIGINS`; in production only https origins | `test_cors.py` |
| What the Planner receives: exactly the allowed fields, no personal data | `test_planning_planner.py` |
| Injected text in OpenStreetMap names can't add a place, a price or a link | `test_injection_osm_names.py` |
| Injected text in the assistant's lookups can't write or leak. The text arrives only as JSON data. A model that obeys it can only propose a change, which the traveller must Apply. A change can't carry a note, a link or an `"apply"`. Nothing §16.6 never sends is in a request. Replies show as plain text | `test_injection_assistant.py`, `test_assistant_proposals.py`, `AssistantPanel.test.tsx` |
| A share link shows only the approved plan and its costs: no IDs, no notes or pins, nothing about the traveller, no budget or what the checks found. Every dead link answers the same 404. The shared page has no controls | `test_sharing.py`, `sharing.test.tsx` |
| Share tokens and reset tokens stay out of the web server's access log, in the address and in the Referer | `security-headers.test.ts` runs nginx's patterns. CI's `web-image` job starts the image |
| The demo account can't write | Every write route names its test in `inventory.DEMO_REFUSED`. A new write route fails CI until it has one |
| Rate limits answer `429` with `Retry-After` | `test_generation_api.py`, `test_destinations.py`, `test_assistant_chat.py`, and against Redis |
| Logs hold no passwords, tokens, emails or note text | `test_log_scrub.py`, `test_register.py`, `test_sessions.py`, `test_llm.py` |
| Security headers, on the web app and the API | `security-headers.test.ts`, the layout check, CI's `web-image` job, `test_security_headers.py` |
| Known advisories in dependencies | `pip-audit` and `npm audit`, in CI |

`test_security_m1.py`, `test_security_m2.py` and `test_security_m4.py` list every
test and CI step behind these checks. They fail if any of them is renamed or removed.

## Security headers

**The web app.** nginx sends these on every page and file. They're defined in one
place, [apps/web/security-headers.conf](../apps/web/security-headers.conf):

| Header | Value | Why |
| --- | --- | --- |
| `Content-Security-Policy` | Scripts, styles, fonts and API calls from the app's own origin only. Images also from `data:` and OpenStreetMap's tile server. No plugins, no framing | §16.7. Injected script can't run, and data can't be sent to another site |
| `X-Content-Type-Options` | `nosniff` | §16.7 |
| `Referrer-Policy` | `strict-origin-when-cross-origin` | §16.7. Other sites see the origin only. OpenStreetMap's tile policy asks for one |
| `X-Frame-Options` | `DENY` | Older browsers' version of `frame-ancestors 'none'` |
| `Permissions-Policy` | camera, microphone, location and payment off | The app uses none of them |
| `Cross-Origin-Opener-Policy` | `same-origin` | A page the app opens can't reach back into it |
| `Strict-Transport-Security` | one year | Browsers keep to https after the first visit. They ignore it over plain http, as on localhost |

**Inline styles are allowed; inline scripts are not.** Three libraries add `<style>`
elements while the app runs:
- sonner, for toasts;
- vaul, for the bottom sheet;
- Radix's scroll lock.

None of them accepts a nonce, and the scroll lock's CSS changes with the page, so
hashes can't list it either. Styles can't run code, so `'unsafe-inline'` is allowed
for `style-src` only.

**Checked three ways:**
- `security-headers.test.ts` pins the policy to the app, the map's tile host (read
  from `MapPanel.tsx`) and nothing else. It also checks that every nginx location
  serving files includes the headers.
- `npm run check:layout` serves the build with the same headers, opens all 28 screens
  and states in headless Chrome, and fails on anything the CSP blocks.
- CI's `web-image` job builds the real image, runs it, and checks every header on a
  page, a deep link, a built asset and a missing file
  (`node scripts/check-headers.mjs <url>`). It also checks that the built script goes
  out compressed (T-411). nginx compresses only `/assets/`, never an API answer: a
  compressed answer that holds a token next to text someone else chose can give the
  token away by its length (BREACH, ADR 0066).

**Loading from a new host.** T-207 did this for Commons photos (`https://upload.wikimedia.org` in `img-src`):
1. Add the host to the right directive in `security-headers.conf`.
2. Update `security-headers.test.ts`, which lists every allowed source.
3. Run `npm run build && npm run check:layout`.

**Checking a deployment:** from `apps/web`, run
`npm run check:headers -- https://<the site>`. Some hosts add headers of their own,
and then a header arrives twice, or with another value. If that happens, turn off the
host's version or make it match.

**The API.** API answers pass through nginx unchanged, and the API can be reached
directly, so it sets its own headers (`app/core/security_headers.py`):
- on every answer: `nosniff` and the same referrer policy;
- under `/api/`:
  - `Cache-Control: no-store`, so tokens and trips are never cached. The event
    stream keeps its own `no-cache`;
  - a policy that loads nothing and allows no framing.

`/docs` gets no policy, because it loads Swagger UI from a CDN.

## Logs

Logs are one JSON line per record. A record holds ids (request, job, user, version),
routes, statuses, durations and error codes. It never holds:
- passwords, tokens or cookies;
- email addresses;
- trip notes;
- prompts or model answers (§16.8).

The code must not log these in the first place: the tests read every record the
auth, trip, worker and LLM paths write. The formatter (`app/core/logging.py`) is a
second line. In each message, each extra field and each stack trace, it masks:
- fields named like a secret (`password`, `token`, `notes`, `email` and others);
- email addresses;
- JWTs and bearer tokens;
- the input that Pydantic echoes in a validation error.

## Dependency audits

CI audits on every push:
- **`pip-audit`** checks every installed Python package, the dev tools included.
  Any known advisory fails it.
- **`npm audit --omit=dev`** checks what ships to browsers. Any advisory fails it.
- **`npm audit`** checks all packages, build tools included. High and critical
  advisories fail it.

**Today:** `pip-audit` finds nothing. `npm audit` lists 3 moderate advisories, all of
one kind:
- a regular-expression slowdown in `semver`, inside `@hey-api/openapi-ts`;
- that's the code generator behind `npm run gen:api`. It runs only on our own config
  and never ships.

The only fix offered is a breaking upgrade of the generator.

**A new advisory can fail a commit that changed nothing**, because the advisory
databases change. When it does:
1. Read the advisory, and decide whether the vulnerable code is reachable.
2. Upgrade the package if a fix exists. An upgrade within the package's version range
   needs only the lock file. A new major version or a new package needs agreeing
   first (CLAUDE.md).
3. If there's no fix and the code isn't reachable, record an exception, with the
   advisory id, the reason and a date to look again:
   - Python: add `--ignore-vuln <id>` to the CI step, with a comment.
   - npm: there's no ignore list. A dev-only package below high already passes. For a
     shipped package, replace it, or pin a fixed version with `overrides` in
     `package.json`, after agreeing to it.

## Settings production refuses

With `APP_ENV=production`, the API and worker don't start when any of these is true:
- `JWT_SECRET` is missing, or shorter than 32 bytes;
- a `WEB_ORIGINS` entry isn't https. The local defaults are `http://localhost`;
- `COOKIE_SECURE` is `false`.

## For the repository owner

These can't be set from the code:
- **Secret scanning and push protection** (§16.7). On GitHub, open **Settings →
  Advanced Security** and turn on **Secret Protection** and **Push protection**.
- **Required checks.** Make CI's jobs required for merging: see the README's "Tests
  and checks".

## Accounts (T-309, ADR 0042)

| Check | Test |
| --- | --- |
| Changing the password needs the current one and ends the other sign-ins | `apps/api/tests/unit/test_account.py` |
| Reset links are single-use, expire after 30 minutes, never name the user, and get the same answer for any email; production logs none | same |
| Password checks and reset requests are rate-limited | same |
| Deleting an account removes its data from every collection, and leaves other users' data | `apps/api/tests/unit/test_account_deletion.py`, `apps/api/tests/integration/test_account_deletion_mongodb.py` |
