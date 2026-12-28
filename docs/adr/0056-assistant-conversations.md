# ADR 0056: Assistant conversations

- Status: accepted
- Date: 2026-12-25
- Related: blueprint ASST-06, §11.1 `conversations`, §12.2, AUTH-04, TRIP-06, AUTH-07;
  task T-301; ADR 0038

## Context

ASST-06: assistant history persisted per trip. §11.1 gives `conversations` as
user_id, trip_id, messages[] (capped), with a TTL of 180 days of inactivity. T-301's
check: history scoped per trip and user.

## Decision

- **One document per (user, trip)**, unique on both. Every query names the user.
- **Messages**: `id`, `role` (`user` or `assistant`), `text` (at most 4,000
  characters) and `created_at`. Later tasks add what a reply carries (tool use,
  proposals). Appends push with `$slice: -200`, so the newest 200 stay and the
  document can't grow without bound.
- **Expiry**: a TTL index on `updated_at`, set on every append, removes a conversation
  180 days after its last message.
- **Deletion**: the trip's chat goes with the trip (`BY_TRIP`, TRIP-06) and every chat
  goes with the account (`BY_USER_ID`, AUTH-07).
- **Reading**: `GET /trips/{id}/assistant/messages` gives the chat oldest first, or an
  empty one. It checks the trip first, so another user's trip is 404
  `trip_not_found`, the same as a missing one. The demo account can read its trips'
  chats.

## Consequences

- The history endpoint exists before the assistant can say anything: sending arrives
  with T-303.
