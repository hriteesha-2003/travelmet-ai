# ADR 0052: Editing and deleting a trip

- Status: accepted
- Date: 2026-12-24
- Related: blueprint TRIP-05, TRIP-06, ITIN-02, §11.2, §12.2; task T-210; ADR 0042 (account deletion)

## Context

TRIP-05: a user can edit a trip's details. Changing the destination, dates,
travellers or budget sets `out_of_date` on the current version. TRIP-06: a user can
delete a trip after confirming, and the delete cascades to its versions, jobs, events
and conversation. T-210's check: no orphans after a delete.

## Decision

- **`PATCH /trips/{id}`** (`TripUpdate`) takes only the fields that change, with the
  rules a new trip has.
  - A new destination is resolved again (time zone, coverage tier). A new start date
    is checked against the destination's time zone, and `end_date` follows.
  - Sending nothing is a 422, and so is null for a required field. `origin` and
    `notes` can be cleared.
  - 409 `job_running` while a plan is being made (it read the old details); the
    repository's update also refuses then. 404 for another user's trip, 403 for the demo.
- **`out_of_date`** stays a flag on the trip, which is where `Trip` already carried it.
  - Edit sets it when the trip has a plan and one of the five plan inputs actually
    changed in value.
  - The save step clears it when the new version planned every day: a generation,
    or a whole-trip regeneration. A one-day regeneration leaves it, because the
    other days were planned from the old details. An edit or a restore leaves it too.
- **`DELETE /trips/{id}`** (204). `app/modules/trips/deletion.py` names everything a
  trip owns:
  - by the trip's id: its versions, candidate pool and jobs;
  - by its jobs: their events, model calls and checkpoint threads.
  - Every query names the user as well. The data goes first and the trip last, so a
    failed delete can be repeated.
  - The trip has no conversation yet (assistant: P1). When there is one, its
    collection must join this list.
  - Refused (409 `job_running`) while a job is active, like account deletion.
  - `test_trip_deletion.py` fails if one of the user's collections has no place in
    the list. The MongoDB test searches every collection for leftovers.
- **Web.**
  - The trip page header has "Edit trip" and "Delete trip", with a confirmation
    dialog. Neither is shown to the demo, and "Edit trip" is hidden while planning.
  - `/trips/:id/edit` is the create form in edit mode. It sends the destination only
    when it was changed, so a curated tier is not re-derived from cache.
  - An out-of-date plan shows a notice with "Plan the trip".
- **Fix found on the way:** the Stepper's − and + buttons had no `type`, so inside a
  form they submitted it. On the create page, pressing + on a complete form saved the
  trip.

## Consequences

- The "Plan again" from the notice is a fresh generation: pins are not kept. The
  notice says so.
- Editing a trip under review does not touch its version. The version stays
  reviewable and is flagged out of date.
