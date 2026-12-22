"""Planning rules: starting values, tuned in the baseline evaluation (§10.4, §19).

These are product rules, not facts about places, so they carry no SourceRef and are
never shown as data. The blueprint names them (pace limits, the day window, candidate
caps, "scored by interest match and distance from centre") but fixes only some of
the numbers; the rest are recorded in docs/adr/0013-planning-graph-and-checkpoints.md.
"""

from pydantic import BaseModel, ConfigDict

from app.modules.trips.options import Interest, Pace


class PaceRules(BaseModel):
    """How full a day may be (§10.2 load context). Clustering sizes days with these;
    the critic's schedule check allows `max_activity_min` + 60 (§10.4)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_activities: int  # sights a day; meals are not counted
    max_activity_min: int  # visit + travel minutes a day (§10.3 "max_activity_minutes")


# Balanced is the §10.3 example (300 minutes); relaxed and packed sit either side.
PACE_RULES: dict[Pace, PaceRules] = {
    "relaxed": PaceRules(max_activities=3, max_activity_min=240),
    "balanced": PaceRules(max_activities=4, max_activity_min=300),
    "packed": PaceRules(max_activities=6, max_activity_min=420),
}

# Research keeps a pool per trip day that is larger than what the Planner is shown
# (about 12 sights and 6 places to eat a day, §10.5), so clustering has room to choose.
ATTRACTIONS_PER_DAY = 20
FOOD_PER_DAY = 10

# Score = INTEREST_WEIGHT × interest match + NEAR_WEIGHT × closeness to the centre, where
# interest match is the share of the trip's interests the place serves and closeness
# falls from 1 at the centre to 0 at the edge of the search radius.
INTEREST_WEIGHT = 0.7
NEAR_WEIGHT = 0.3

# Which trip interests each kind of place serves (kinds from app/integrations/places.py).
# None serves "nightlife": the places query fetches no bars or clubs.
KIND_INTERESTS: dict[str, tuple[Interest, ...]] = {
    "museum": ("culture",),
    "gallery": ("art", "culture"),
    "viewpoint": ("photography", "nature"),
    "zoo": ("nature",),
    "aquarium": ("nature",),
    "theme_park": (),
    "attraction": (),
    "monument": ("history", "photography"),
    "castle": ("history", "culture", "photography"),
    "fort": ("history", "culture", "photography"),
    "palace": ("history", "culture", "photography"),
    "ruins": ("history", "photography"),
    "archaeological_site": ("history", "photography"),
    "city_gate": ("history", "photography"),
    "tomb": ("history",),
    "memorial": ("history",),
    "park": ("nature",),
    "garden": ("nature",),
    "nature_reserve": ("nature", "photography"),
    "place_of_worship": ("culture",),
    "marketplace": ("shopping", "food", "culture"),
    "mall": ("shopping",),
    "restaurant": ("food",),
    "cafe": ("food",),
    "fast_food": ("food",),
    "food_court": ("food",),
}
# OSM's museum=* says what a museum is about.
MUSEUM_SUBJECTS: dict[str, tuple[Interest, ...]] = {
    "art": ("art",),
    "history": ("history",),
    "archaeological": ("history",),
    "military": ("history",),
    "local": ("history",),
    "heritage": ("history",),
}


def interests_of(kind: str, tags: dict[str, str]) -> list[Interest]:
    """The trip interests a place serves, in a fixed order."""
    found = set(KIND_INTERESTS.get(kind, ()))
    if kind == "museum":
        found.update(MUSEUM_SUBJECTS.get(tags.get("museum", ""), ()))
    return sorted(found)
