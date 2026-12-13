# ADR 0003: Sessions: short JWT access tokens plus rotating refresh-token families

- Status: accepted (2026-12-13), T-102
- Relates to: blueprint §16.1, §11.1 (`refresh_tokens`), AUTH-02, AUTH-03, AUTH-09, assumption A-14

## Context

§16.1 fixes the shape: an HS256 access token (15 min; `sub`, `iat`, `exp`, `jti`,
`role`) held in browser memory, and an opaque 256-bit refresh token (7 days) in an
httpOnly, Secure, SameSite=Strict cookie on path `/api/v1/auth`, stored only as a
SHA-256 hash, rotated on every use, with reuse revoking the whole family. A-14 asks
us to check current JWT guidance before relying on it.

## Decision

- **Library:** PyJWT 2.15 (`pyjwt>=2.15,<3`), added with the user's approval.
- **Signing key:** `JWT_SECRET`, at least 32 bytes. The API refuses to start in
  production without it. In development and test, an unset or empty value makes a
  random per-process key, so everyone is signed out when the API restarts.
- **Decoding** pins `algorithms=["HS256"]`, never the token's own header, so `none`
  and other algorithms are rejected. It requires `sub`, `role`, `jti`, `iat`, `exp`, `iss`
  and `aud`, and checks `iss=travelmet-api` and `aud=travelmet-web` (not in §16.1; added
  per RFC 8725's advice to validate issuer and audience). The role must be `user` or `demo`.
- **Refresh tokens** are `secrets.token_urlsafe(32)`. Only the SHA-256 hex is stored; a fast
  hash is fine because the input is already 256 random bits. The `refresh_tokens`
  collection is indexed on unique `token_hash`, `user_id` and `family_id`, with a TTL index on
  `expires_at` so expired rows delete themselves.
- **Rotation** is a compare-and-set (`find_one_and_update` where `rotated_at` is null
  and the token is not revoked). If two requests race with one token, one wins and the
  other counts as reuse, which revokes the family. That is the safe side to fail on.
- **Families:** login starts a family (a UUID). Refresh issues the next token in the same
  family. Reuse or logout revokes every token in it. Other sign-ins (families) of the same
  user are not affected.
- **CSRF** (refresh and logout): require header `X-Travelmet-CSRF: 1` and an `Origin` in
  `WEB_ORIGINS`. SameSite=Strict is the second layer. Login needs no CSRF check because it
  takes credentials in the body and reads no cookie.
- **Errors:** wrong email and wrong password give the same 401 `invalid_credentials`. An
  unknown email still runs one argon2 verify, so timing doesn't reveal which emails
  exist. Every refresh failure is 401 `auth_required` and clears the cookie; the logs
  record the reason (`unknown`, `revoked`, `expired`, `no_user`, or a `refresh_token_reuse` warning).
- **Paths:** the API now serves every route under `/api/v1`, so the cookie path matches.
  Vite and nginx forward `/api/*` unchanged. This replaces the T-101 setup, where the
  proxies stripped `/api`. `/health` is also served at the root.
- **Ownership:** looking up a refresh token by its hash cannot take a `user_id`, because
  finding the user is the point. It is the one documented exception in this module.
  Revocation filters by both `user_id` and `family_id`.

## A-14 findings (JWT)

Checked against the OWASP JWT Cheat Sheet and RFC 8725 (JWT Best Current Practices):
pin an algorithm allow-list and reject `none`; use a key with at least as many bits as
the hash output (256 for HS256); validate `exp`, `iss` and `aud`; keep access tokens
short-lived. All of these are applied above. PyJWT also warns at runtime about HMAC
keys shorter than the hash, which backs up the 32-byte minimum.

Not verified: I read only the titles and summaries of those sources in this session,
not the full current text, and a revision of RFC 8725 is in draft. Re-read
both before release, as for ADR 0002.

## Consequences

- Access tokens can't be revoked before they expire, so a stolen one works for up to 15
  minutes. §16.1 accepts this.
- The frontend (T-104) must send `X-Travelmet-CSRF: 1` on refresh and logout, and use
  `credentials: "include"`. The existing API client already sets the second.
- Changing `JWT_SECRET` signs everyone out at their next request; refresh tokens survive
  and issue new access tokens, because they don't depend on the key.
