# ADR 0039: Security hardening: headers, log scrubbing, audits, demo writes

- Status: accepted
- Date: 2026-12-24
- Related: blueprint §16.1, §16.2, §16.7, §16.8, §16.10, AC-15; task T-412; ADRs 0020
  (map tiles), 0025 (M1 security tests), 0031 (layout check), 0032 (deployment)

## Context

T-412 asks for:
- dependency audits with `pip-audit` and `npm audit`;
- a check of the security headers;
- a log scrub test;
- CORS;
- rate-limit tests;
- proof that the demo role can't write.

Its check is "Checks pass".

§16.7 asks the web host to send a CSP limited to the app, map tile and image hosts,
plus `nosniff` and `strict-origin-when-cross-origin`. Nothing sent headers before
this task. The rate-limit and demo tests existed, but nothing stopped a new write
route from shipping without a demo test.

## Decision

- **One header list.** `apps/web/security-headers.conf` is an nginx include file,
  used by every location that serves the app's files. vite preview reads the same
  file (`scripts/security-headers.mjs`), so the build is tested under the real
  headers.
- **The CSP:**
  - `default-src`, `script-src`, `connect-src`, `font-src`, `base-uri` and
    `form-action` are `'self'`;
  - `img-src` is `'self' data:` plus OpenStreetMap's tile server;
  - `object-src` and `frame-ancestors` are `'none'`;
  - `style-src` also allows `'unsafe-inline'`. sonner, vaul and Radix's scroll lock
    insert `<style>` elements at run time and take no nonce, and the scroll lock's
    CSS varies, so hashes can't list it. Scripts get no such allowance.

  Also sent: `nosniff`, `strict-origin-when-cross-origin`, `X-Frame-Options: DENY`,
  a Permissions-Policy that turns off camera, microphone, location and payment, COOP
  `same-origin`, and HSTS for a year.
- **Checked three ways:**
  - a web unit test pins every allowed source. The tile host is read from
    `MapPanel.tsx`;
  - the layout check opens the 21 P0 screens under the policy and fails on any
    violation. Map tiles are answered in Chrome with a blank image, so the CSP still
    rules on each tile, and no request reaches openstreetmap.org. DevTools' own URL
    blocking acts before the CSP, so it hid a missing tile host;
  - CI's `web-image` job builds the nginx image and checks every header on a page,
    a deep link, an asset and a 404.
- **The API sets its own headers**, because its answers pass through nginx
  unchanged:
  - `nosniff` and the referrer policy everywhere;
  - under `/api/`, `Cache-Control: no-store` (unless the route chose one) and
    `default-src 'none'; frame-ancestors 'none'`;
  - none of these on `/docs`.
- **Logs:**
  - the code passes no secrets, and tests read the records of the auth, trip, worker
    and LLM paths;
  - the JSON formatter also masks, in messages, extras and stack traces: secret-named
    fields, emails, JWTs, bearer tokens, and Pydantic's echoed `input_value`. A
    validation error inside a worker crash would otherwise print a trip's notes.
- **Audits in CI:**
  - `pip-audit` (added to the `dev` extra, as agreed) over the installed
    environment: any advisory fails;
  - `npm audit --omit=dev`: any advisory in shipped packages fails;
  - `npm audit`: high or critical anywhere fails.
- **Demo writes:** `inventory.DEMO_REFUSED` maps every non-GET, non-public route to
  the test that shows the demo is refused. A new write route fails CI until it has
  one.
- **Production settings:** startup refuses `WEB_ORIGINS` that aren't https, and
  `COOKIE_SECURE=false`.
- **The registry:** `test_security_m2.py` lists every test and CI step behind
  T-412's checks, like `test_security_m1.py` for T-135.

## Consequences

- Loading from a new host means changing the conf file and the web test, and
  passing the layout check. T-207's images from Commons will need this.
- The 3 moderate npm advisories pass. They're in `@hey-api/openapi-ts`, a dev-only
  code generator. A new advisory can fail CI on an unchanged commit;
  `docs/security.md` says what to do.
- A host that adds its own headers can make the deployed header check fail. Then
  its version must be turned off or made to match.
- **Not verified here:** the image build and the `web-image` job. There's no Docker
  on this machine, so they first run in CI.
- **The repository owner** must turn on GitHub's secret scanning and push
  protection (§16.7). Code can't do that.
- Login and whole-API rate limits stay P1 (§16.3).
