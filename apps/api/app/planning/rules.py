"""Planning rules: starting values, tuned in the baseline evaluation (§10.4, §19).

These are product rules, not facts about places, so they carry no SourceRef and are
never shown as data. The blueprint names them (pace limits, the day window, candidate
caps, "scored by interest match and distance from centre") but fixes only some of
the numbers; the rest are recorded in docs/adr/0013-planning-graph-and-checkpoints.md.
"""

from pydantic import BaseModel, ConfigDict

from app.integrations.routing import LegMode
from app.modules.trips.options import Interest, Pace, Transport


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

# Cluster into days shows the Planner this many per day (§10.5: "about 12 attractions
# and 6 restaurants per day", to keep prompts small for local models).
PLANNER_ATTRACTIONS_PER_DAY = 12
PLANNER_FOOD_PER_DAY = 6

# Each day's group holds at least this many times its pace's stops (or an equal share
# of a thin pool), so the Planner and the critic's swaps (§10.4) have nearby choices.
DAY_CHOICE = 2

# The critic's travel checks (§10.4): travel over 30% of a day's active time (visit plus
# travel minutes), or any leg over 60 minutes, draws a warning. Suggested days stay
# within both. A percentage, so the comparison is exact.
TRAVEL_SHARE_WARN_PCT = 30
LONG_LEG_MIN = 60

# §8.5: a leg up to 1.5 km is walked, whatever the trip's transport.
WALK_MAX_M = 1500


def leg_mode(transport: Transport, distance_m: float) -> LegMode:
    """How a traveller covers one leg. Longer legs use the trip's transport; "mixed"
    takes a taxi (or auto-rickshaw) beyond walking distance. No transit routing exists
    (D-11): transit time is the §8.3 rule, driving time × 1.5."""
    if transport == "walking" or distance_m <= WALK_MAX_M:
        return "walk"
    return "transit" if transport == "public_transit" else "taxi"


# Score = INTEREST_WEIGHT × interest match + MEANING_WEIGHT × semantic match
#       + NOTABLE_WEIGHT × notability + NEAR_WEIGHT × closeness to the centre (ADR 0072):
# - interest match: the share of the trip's interests the place serves, by its tags;
# - semantic match: how close the place's description is to the trip's style and
#   interests, by embedding, scaled to 0–1 across the trip's places (0 without a model);
# - notability: how many languages write about it (ADR 0079), ½ when only tagged as a sight
#   or a heritage site, else 0; for a place to eat, how well it is described. It makes a
#   city's famous places outrank a market stall;
# - closeness: 1 at the centre, falling to 0 at the edge of the search radius.
INTEREST_WEIGHT = 0.3
MEANING_WEIGHT = 0.2
NOTABLE_WEIGHT = 0.4
# ADR 0079: a sight with a Wikidata item starts at FAME_FLOOR and reaches 1 with pages in
# FAME_FULL languages or more. A place whose name is an advert, or names no place at all,
# and an office or military land, lose DOUBTFUL_WEIGHT: chosen only when nothing else is left.
FAME_FLOOR, FAME_FULL = 0.2, 25
FAME_UNCOUNTED = 3  # languages assumed for a place with a Wikipedia tag but no Wikidata item
DOUBTFUL_WEIGHT = 0.4
# A place to eat has no Wikipedia entry as a rule: how well it is described stands in.
EATING_TAGS = ("cuisine", "opening_hours", "website", "phone", "addr:street")
EATING_FULL = 3  # this many of them count as well described
NEAR_WEIGHT = 0.1
# PERS-02 (T-307): a kind of place the traveller's ratings agree they like scores this
# much higher, one they agree they don't this much lower (app/modules/feedback/signals.py).
# Enough to reorder places of similar merit, not to put an unwanted kind first.
SIGNAL_WEIGHT = 0.15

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
        # With no subject given, a museum is about a place's past more often than not.
        found.update(MUSEUM_SUBJECTS.get(tags.get("museum", "history"), ()))
    if tags.get("historic", "no") != "no":  # a museum or temple in a historic building
        found.add("history")
    return sorted(found)


# --- The Planner's request (§10.3, T-123) -----------------------------------------------

# The hours the Planner schedules in (§10.3 example). The critic's feasibility check
# allows 08:00–22:00 (§10.4), so a plan that keeps to this window passes it.
DAY_WINDOW = ("09:00", "21:00")

# Whether a place is visited indoors, for weather hints, when OSM has no `indoor` tag.
# Kinds in neither set (forts, palaces, tombs, markets) are partly both: unknown.
INDOOR_KINDS = frozenset({"museum", "gallery", "aquarium", "mall", "place_of_worship"})
OUTDOOR_KINDS = frozenset(
    {
        "viewpoint",
        "zoo",
        "theme_park",
        "monument",
        "ruins",
        "archaeological_site",
        "city_gate",
        "memorial",
        "park",
        "garden",
        "nature_reserve",
    }
)

# A sight's cost band, from its entry fee measured in the destination's own lunch
# price (the trip's meal tier), so the band means the same in every currency:
# free; "low" up to 1 lunch; "medium" up to 3; "high" above. Unknown without both.
COST_BAND_LOW_LUNCHES = 1
COST_BAND_MEDIUM_LUNCHES = 3

# Text from users and maps is cut to these lengths before it reaches a model (§16.4).
MAX_PLACE_NAME = 100
MAX_TAG_TEXT = 100  # opening_hours, cuisine


# --- The critic and revisions (§10.4, §10.5, T-124) --------------------------------------

MAX_ATTEMPTS = 3  # Planner attempts: the first and at most 2 revisions (§10.5)

# Schedule feasibility: critical when a day's visit + travel minutes exceed the pace's
# maximum by more than this, or any stop falls outside the critic's window.
FEASIBLE_SLACK_MIN = 60
EARLIEST, LATEST = "08:00", "22:00"
# Excessive travel above this share of the day's active time is critical (§10.4).
TRAVEL_SHARE_CRITICAL_PCT = 50

# A slot's name follows its start time: afternoon from 12:00, evening from 17:00.
AFTERNOON_FROM, EVENING_FROM = "12:00", "17:00"
# When the critic recomputes start times, they round up to this many minutes.
TIME_STEP_MIN = 5

# Meal periods: a place to eat starting in these windows is the day's lunch or dinner.
# The critic inserts a missing one at the given time (PLAN-14).
LUNCH_WINDOW, LUNCH_AT = ("11:30", "15:00"), "13:00"
DINNER_WINDOW, DINNER_AT = ("18:00", "22:00"), "19:30"

# Why-line filter (§10.4, §16.5): no digits, currency, links or superlatives.
SUPERLATIVES = (
    "best",
    "most",
    "greatest",
    "finest",
    "top",
    "must-see",
    "must see",
    "must-visit",
    "unmissable",
    "world-class",
    "world class",
    "famous",
    "iconic",
    "ultimate",
    "number one",
)
CURRENCY_WORDS = ("rupee", "rupees", "rs", "inr", "dollar", "dollars", "usd", "sgd", "euro")

# --- The budget (§8.5) -------------------------------------------------------------------

BUFFER_PCT = 10  # of the known subtotal (§8.5)
TAXI_SEATS = 4  # travellers per taxi: a larger group takes more than one

# --- Day notes (ITIN-10, T-125): templates from data, never the model ------------------

WALK_NOTE_MIN_KM = 1.0  # a day with less walking than this gets no walking note
RAIN_NOTE_PCT = 40  # forecast chance, or share of past years, from which rain is noted
EARLY_START_BEFORE = "09:00"  # a first stop before this is an early start
MAX_LINKS = 5  # per activity (§11.4)
