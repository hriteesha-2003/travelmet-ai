# ADR 0061: Ratings (thumbs and reasons)

- Status: accepted
- Date: 2026-12-25
- Related: blueprint PERS-01, PERS-02, §11.1, §12.2, §14 (FeedbackThumbs), §16.4,
  §16.9, AUTH-04; task T-306; ADRs 0060

## Context

PERS-01: thumbs up or down on activities, itineraries and assistant replies, with an
optional reason. §11.1: a `feedback` collection (user_id, target {type, id}, rating,
reason; index user_id + target.type). §12.2: `POST /feedback`, `GET /feedback`.
T-306's check: a rating is stored with its target. PERS-02 (T-307) later counts
ratings by category.

## Decision

- **Targets.** A rating names its target, and the API checks it is the user's:
  - a stop: `{type: activity, id, version_id}`. A stop's id is unique only within its
    version;
  - a plan: `{type: itinerary, id}`, the version's id;
  - an assistant reply: `{type: assistant_reply, id, trip_id}`. It must be the
    assistant's, and not a failed reply, which is our own text.

  Anything else answers 404 (`version_not_found`, `activity_not_found`,
  `message_not_found`), the same as a missing target (AUTH-04).
- **One rating per user per target.** A `key` field names the target (unique with
  `user_id`), and a POST is the whole rating: rating again replaces it, reason included.
  There is no "unrate": the thumbs switch between up and down. T-308's page clears what
  was learned.
- **Reasons are a closed list per target and rating**, not typed text:
  - a stop or a plan, thumbs up: fits my interests, good value;
  - a stop, thumbs down: not my interest, too expensive, too far, wrong information;
  - a plan, thumbs down: the same, with too rushed in place of too far;
  - a reply: helpful; or not helpful, wrong information.

  A rating then holds no personal details and nothing to scrub (§16.4, §16.8), and
  PERS-02 can tell "not my interest" from "too far": only the first says something
  about the kind of place.
- **What a stop was.** The rating keeps the place's id, name and kind (museum, fort,
  restaurant…), because the plan may be edited or deleted. Stored places now record
  their kind (`Place.kind`, from the OSM tags the planner already had). Plans made
  before have none, so their stops' ratings have no kind.
- **Ratings are the user's, not the trip's.** §16.9 keeps feedback "until the user
  deletes them or the account", with preferences, and TRIP-06's cascade doesn't include
  it. Deleting a trip keeps its ratings, and deleting the account removes them. Both
  deletion lists name the collection, so the deletion tests cover it.
- **The web.** `FeedbackThumbs` appears on each stop card and on "How is this plan?"
  after the days, on the trip page (S8). The trip's assistant replies have it too
  (S10). The thumbs are toggle buttons ("Thumbs up for Amber Fort", `aria-pressed`).
  After a rating, its reasons are offered as toggle chips. Each choice is saved at once.
  `GET /feedback?trip_id=` shows the ratings already given. The demo sees no thumbs: it
  writes nothing (403 `demo_read_only`).

## Consequences

- `GET /feedback` lists the newest 500, filtered by trip or target type. That is
  enough for one trip's page, not an export.
- The reason lists are written twice, in the API's schemas and in the web's
  `feedback.ts`. A mismatch shows as a 422.
- Ratings of a deleted trip stay until T-308's clear or the account's deletion.
