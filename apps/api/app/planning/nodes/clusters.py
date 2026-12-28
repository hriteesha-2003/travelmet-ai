"""Cluster into days (§10.2, T-122): nearby candidates, one group per trip day → `clusters`.

1. The best sights (at most 100, OSRM's table limit) get a road matrix from OSRM
   (cached). When OSRM fails, the adapter's straight-line estimate stands in,
   labelled, and clustering continues (§9.2, ADR 0007).
2. k-medoids on road distance, k = trip days. PAM's BUILD step picks the most central
   places as day centres. Every place joins its nearest centre, so a neighbourhood
   stays on one day; a day with fewer than twice its pace's stops (or an equal share
   of a thin pool) then takes the places cheapest to move, so every day has choices.
   Each centre moves to its group's most central place, and places are assigned
   again, until nothing changes.
3. Each day offers the Planner its best 12 sights and the 6 nearest places to eat
   (§10.5). A place to eat goes to one day only.
4. Each day's offered places (sights, then food) get one road table from OSRM
   (cached): the critic and the budget measure the day's legs with it (T-124), as
   validation never calls an external service (§10.2).
5. Each day's `suggested` stops are its best sights in score order, each put at its
   cheapest place in the route while the day stays within its pace (at most
   `max_activities` stops; visit plus travel at most `max_activity_min`) and the
   critic's travel checks (travel at most 30% of the day, no leg over 60 minutes,
   §10.4). Travel follows the trip's transport, with legs up to 1.5 km walked (§8.5).
   So no day exceeds its pace limits, and the suggestion doubles as a fallback order.

Everything is deterministic: ties go to the better-scored place, which comes first in
the research pool.
"""

import math
from collections.abc import Sequence
from itertools import pairwise

from langgraph.runtime import Runtime

from app.integrations.routing import MAX_POINTS, Matrix, Point, fallback_matrix, travel_minutes
from app.modules.destinations.service import distance_km
from app.planning.deps import PlanDeps, step
from app.planning.rules import (
    DAY_CHOICE,
    LONG_LEG_MIN,
    PLANNER_ATTRACTIONS_PER_DAY,
    PLANNER_FOOD_PER_DAY,
    TRAVEL_SHARE_WARN_PCT,
    PaceRules,
    leg_mode,
)
from app.planning.state import (
    Candidate,
    Candidates,
    Clusters,
    DayCluster,
    PlanContext,
    PlanState,
    RouteTable,
)

NODE = "cluster_days"
MAX_ROUNDS = 20  # k-medoids rounds; it settles in a few

Grid = Sequence[Sequence[float]]


async def cluster_days(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    context, candidates = state["context"], state["candidates"]
    async with step(deps, NODE, "Grouping nearby places into days"):
        clusters = await group(deps, context, candidates)
    places = sum(len(d.attractions) + len(d.food) for d in clusters.days)
    days = len(clusters.days)
    # The planning screen's wording (§S6): "Grouped into {n} days".
    message = f"Grouped into {days} {'day' if days == 1 else 'days'}"
    if clusters.approximate:
        message += " (travel times are estimates)"
    await deps.job.progress.node(
        "completed",
        NODE,
        message,
        {"places": places, "days": days, "approximate": clusters.approximate},
    )
    return {"clusters": clusters}


async def group(deps: PlanDeps, context: PlanContext, candidates: Candidates) -> Clusters:
    pool = candidates.attractions[:MAX_POINTS]  # best first
    matrix = await deps.services.routing.matrix([Point(lat=c.lat, lon=c.lon) for c in pool])
    minutes = _travel(matrix, context)
    least = min(DAY_CHOICE * context.rules.max_activities, PLANNER_ATTRACTIONS_PER_DAY)
    groups = k_medoids(_symmetric(matrix.distance_m), len(context.dates), least)
    groups.sort(key=lambda g: g[0] if g else len(pool))  # the day with the best sight first

    offered = [members[:PLANNER_ATTRACTIONS_PER_DAY] for members in groups]
    routes = [suggest(sights, pool, minutes, context.rules) for sights in offered]
    # Places to eat near the suggested stops; near the offered ones if none fit.
    near = [[pool[i] for i in r or o] for r, o in zip(routes, offered, strict=True)]
    food = _food_by_day(candidates.food, near)
    by_id = {c.id: c for c in candidates.food}

    days: list[DayCluster] = []
    for number, (day, sights, route, eat) in enumerate(
        zip(context.dates, offered, routes, food, strict=True), start=1
    ):
        visit, travel, _ = _day(route, pool, minutes)
        places = [pool[i] for i in sights] + [by_id[i] for i in eat]
        points = [Point(lat=c.lat, lon=c.lon) for c in places]
        # A day left empty (more days than places) has nothing to route.
        table = (
            await deps.services.routing.matrix(points)
            if points
            else fallback_matrix([], "no_places")
        )
        days.append(
            DayCluster(
                day=number,
                date=day,
                attractions=[pool[i].id for i in sights],
                food=eat,
                suggested=[pool[i].id for i in route],
                visit_min=visit,
                travel_min=travel,
                routes=RouteTable(ids=[c.id for c in places], matrix=table),
            )
        )
    return Clusters(days=days, approximate=matrix.approximate, travel_source=matrix.source)


def k_medoids(cost: Grid, k: int, least: int) -> list[list[int]]:
    """`k` groups of point indices, each in index order. Every group gets at least
    `least` points (an equal share when there are fewer); the others join their
    nearest centre. Fewer points than groups leaves the extra groups empty."""
    n = len(cost)
    used = min(k, n)
    if used == 0:
        return [[] for _ in range(k)]
    least = max(1, min(least, n // used))
    medoids = _build(cost, used)
    groups = _assign(cost, medoids, least)
    for _ in range(MAX_ROUNDS):
        moved = [_central(cost, g) for g in groups]
        if moved == medoids:
            break
        medoids = moved
        groups = _assign(cost, medoids, least)
    return groups + [[] for _ in range(k - used)]


def _build(cost: Grid, k: int) -> list[int]:
    """PAM's BUILD: the most central point, then each point that most lowers the total
    distance to the nearest centre."""
    n = len(cost)
    first = min(range(n), key=lambda i: (sum(cost[i]), i))
    medoids = [first]
    nearest = list(cost[first])
    while len(medoids) < k:
        best, best_gain = -1, -1.0
        for c in range(n):
            if c in medoids:
                continue
            gain = sum(max(nearest[j] - cost[c][j], 0.0) for j in range(n))
            if gain > best_gain:
                best, best_gain = c, gain
        medoids.append(best)
        nearest = [min(nearest[j], cost[best][j]) for j in range(n)]
    return medoids


def _assign(cost: Grid, medoids: list[int], least: int) -> list[list[int]]:
    """The cheapest way to share the points among the centres when every group needs at
    least `least` points (≤ points ÷ groups). Every point starts at its nearest centre.
    Each missing place in a short group is then filled along the cheapest chain of
    moves: a group that can spare a point gives one to the next group, and so on, to
    the short group. (Successive shortest paths: the result stays the cheapest for its
    group sizes, so a far group takes a neighbour's place, not a distant one.)"""
    n, k = len(cost), len(medoids)
    centres = set(medoids)
    owner = [min(range(k), key=lambda g: (cost[i][medoids[g]], g)) for i in range(n)]
    for g, m in enumerate(medoids):  # a centre stays in its own group, even on a tie
        owner[m] = g
    sizes = [owner.count(g) for g in range(k)]
    while any(size < least for size in sizes):
        # The cheapest point to move from each group to each other: (added cost, point).
        cheapest: dict[tuple[int, int], tuple[float, int]] = {}
        for i in range(n):
            if i in centres:
                continue
            g = owner[i]
            for h in range(k):
                move = (cost[i][medoids[h]] - cost[i][medoids[g]], i)
                if h != g and move < cheapest.get((g, h), (math.inf, n)):
                    cheapest[g, h] = move
        # Bellman–Ford from every group that can spare a point (k is small). No cycle
        # of moves lowers the cost, as the assignment is the cheapest for its sizes.
        dist = [0.0 if size > least else math.inf for size in sizes]
        via: list[tuple[int, int] | None] = [None] * k
        for _ in range(k - 1):
            for (g, h), (added, i) in cheapest.items():
                if dist[g] + added < dist[h]:
                    dist[h], via[h] = dist[g] + added, (g, i)
        h = min((g for g in range(k) if sizes[g] < least), key=lambda g: (dist[g], g))
        sizes[h] += 1
        while (link := via[h]) is not None:  # back along the chain to the giving group
            g, i = link
            owner[i], h = h, g
        sizes[h] -= 1
    return [[i for i in range(n) if owner[i] == g] for g in range(k)]


def _central(cost: Grid, members: list[int]) -> int:
    return min(members, key=lambda i: (sum(cost[i][j] for j in members), i))


def suggest(
    options: list[int], pool: Sequence[Candidate], minutes: Grid, rules: PaceRules
) -> list[int]:
    """The best-scored options that fit one day, in visiting order. Each is put at its
    cheapest position in the route, or left out when no position keeps the day within
    its pace and the critic's travel checks."""
    route: list[int] = []
    for option in options:
        if len(route) == rules.max_activities:
            break
        if pool[option].visit_min.value is None:
            continue  # no visit time to plan with
        fits = []
        for at in range(len(route) + 1):
            tried = [*route[:at], option, *route[at:]]
            visit, travel, longest = _day(tried, pool, minutes)
            if fits_the_day(visit, travel, longest, rules):
                fits.append((travel, at, tried))
        if fits:  # on a tie, the later position: the day keeps its best-first order
            route = min(fits, key=lambda f: (f[0], -f[1]))[2]
    return route


def fits_the_day(visit: int, travel: int, longest: float, rules: PaceRules) -> bool:
    """Within the pace (§10.2) and the critic's travel checks (§10.4)."""
    active = visit + travel
    return (
        active <= rules.max_activity_min
        and 100 * travel <= TRAVEL_SHARE_WARN_PCT * active
        and longest <= LONG_LEG_MIN
    )


def _day(route: list[int], pool: Sequence[Candidate], minutes: Grid) -> tuple[int, int, float]:
    """A route's visit minutes, travel minutes (rounded up) and longest leg."""
    legs = [minutes[a][b] for a, b in pairwise(route)]
    visit = sum(pool[i].visit_min.value or 0 for i in route)
    return visit, math.ceil(sum(legs)), max(legs, default=0.0)


def _symmetric(cells: list[list[float]]) -> list[list[int]]:
    """One-way streets make A→B and B→A differ; nearness is the average of the two, in
    whole metres, so sums compare exactly and equal costs are true ties."""
    n = len(cells)
    return [[round((cells[i][j] + cells[j][i]) / 2) for j in range(n)] for i in range(n)]


def _travel(matrix: Matrix, context: PlanContext) -> list[list[float]]:
    """Minutes from each place to each other by the trip's transport (§8.3, §8.5)."""
    return [
        [
            travel_minutes(d, t, leg_mode(context.transport, d))
            for d, t in zip(d_row, t_row, strict=True)
        ]
        for d_row, t_row in zip(matrix.distance_m, matrix.duration_s, strict=True)
    ]


def _food_by_day(food: Sequence[Candidate], days: list[list[Candidate]]) -> list[list[str]]:
    """Each place to eat to the day whose sights are nearest (in a straight line), up
    to PLANNER_FOOD_PER_DAY a day, nearest pairs first; so each day's list is nearest
    first."""
    pairs = sorted(
        (min(distance_km(f.lat, f.lon, s.lat, s.lon) for s in sights), i, d)
        for i, f in enumerate(food)
        for d, sights in enumerate(days)
        if sights
    )
    chosen: list[list[str]] = [[] for _ in days]
    used: set[int] = set()
    for _, i, d in pairs:
        if i not in used and len(chosen[d]) < PLANNER_FOOD_PER_DAY:
            chosen[d].append(food[i].id)
            used.add(i)
    return chosen
