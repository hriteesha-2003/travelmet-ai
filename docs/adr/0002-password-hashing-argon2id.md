# ADR 0002: Password hashing with argon2id (argon2-cffi)

- Status: accepted (2026-12-13), T-101
- Relates to: blueprint §16 (passwords), AUTH-01, assumption A-14

## Context

§16 requires argon2id "with the library's recommended parameters", 8–128 characters,
a small common-password list, and passwords never logged or returned. §6 names
`pwdlib` or `argon2-cffi`. A-14 asks us to check current OWASP guidance on argon2id
parameters before relying on them (M1a).

## Decision

- Use **argon2-cffi 25.1** directly (`pwdlib` would only wrap it).
- Pin the parameters in code: **argon2id, t=3, m=64 MiB, p=4**. These are
  argon2-cffi's defaults (the RFC 9106 "low memory" profile); pinning them stops a
  library upgrade from changing them silently. Each hash stores its parameters,
  so raising them later still verifies older hashes.
- Hash and verify in a worker thread (`asyncio.to_thread`) so the ~tens of ms of
  CPU work does not block the event loop.
- Passwords are `SecretStr` in request models so a logged model prints `**********`.

## A-14 findings (argon2id part)

- OWASP Password Storage Cheat Sheet: minimum m=19 MiB, t=2, p=1, or an
  equivalent such as m=46 MiB, t=1, p=1. Our m=64 MiB, t=3 exceeds that.
- Secondary sources quote an older 15 MiB minimum; the current figure is 19 MiB.
  Either way we are above it.
- RFC 9106 recommends far more memory (2 GiB first choice), which is not
  practical for a web login on modest hardware; its 64 MiB profile is what we use.
- Read via search summaries, not the live cheat sheet page. **Re-read the live
  page before release** (and the JWT part of A-14 at T-102).

## Consequences

- About 64 MiB of memory per concurrent hash. With a few simultaneous sign-ups or
  logins that is fine for the API container; the AUTH-08 rate limit (P1) caps abuse.
- The common-password list is a small starter list (`app/modules/auth/common_passwords.txt`).
  A larger published list can replace it without code changes.
