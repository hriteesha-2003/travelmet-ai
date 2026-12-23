"""Legs between a day's stops, for the critic and the budget (§8.3, §8.5, T-124).

Read from the road tables `cluster_days` stored per day, so nothing here calls OSRM
(§10.2: validation cannot fail on I/O). A pair that no table holds (a stop moved to
another day) gets the routing adapter's straight-line estimate, labelled approximate.
Times follow the trip's transport, with legs up to 1.5 km walked (§8.5).
"""

from collections.abc import Mapping
from dataclasses import dataclass

from app.core.provenance import SourceRef
from app.integrations.routing import Leg, LegMode, Point, fallback_matrix, leg, travel_minutes
from app.modules.trips.options import Transport
from app.planning.rules import leg_mode
from app.planning.state import Candidate, Clusters

NOT_IN_TABLES = "not_in_route_tables"


@dataclass(frozen=True)
class Hop:
    distance_m: float
    minutes: float
    mode: LegMode
    approximate: bool
    source: SourceRef | None = None  # where the road distance came from


class Travel:
    def __init__(
        self, clusters: Clusters, places: Mapping[str, Candidate], transport: Transport
    ) -> None:
        self._tables = [
            ({place_id: n for n, place_id in enumerate(d.routes.ids)}, d.routes.matrix)
            for d in clusters.days
        ]
        self._places = places
        self._transport = transport
        self._cache: dict[tuple[str, str], Hop] = {}

    def hop(self, a: str, b: str) -> Hop:
        if (a, b) not in self._cache:
            self._cache[a, b] = self._measure(a, b)
        return self._cache[a, b]

    def hops(self, route: list[str]) -> list[Hop]:
        return [self.hop(a, b) for a, b in zip(route, route[1:], strict=False)]

    def minutes(self, route: list[str]) -> float:
        return sum(h.minutes for h in self.hops(route))

    def leg(self, a: str, b: str) -> Leg:
        """The hop as the itinerary shows it: distance and minutes with their sources
        (OSRM, or the straight-line estimate; walking and transit times `derived`)."""
        mode = self.hop(a, b).mode
        for index, matrix in self._tables:
            if a in index and b in index:
                return leg(matrix, index[a], index[b], mode)
        start, end = self._places[a], self._places[b]  # the critic rejected unknown ids
        points = [Point(lat=start.lat, lon=start.lon), Point(lat=end.lat, lon=end.lon)]
        return leg(fallback_matrix(points, NOT_IN_TABLES), 0, 1, mode)

    def _measure(self, a: str, b: str) -> Hop:
        if a == b:
            return Hop(0.0, 0.0, "walk", approximate=False)
        for index, matrix in self._tables:
            if a in index and b in index:
                i, j = index[a], index[b]
                approximate = matrix.approximate or (i, j) in set(matrix.approximate_pairs)
                source = leg(matrix, i, j, "taxi").km.source  # the cell's own source
                return self._hop(
                    matrix.distance_m[i][j], matrix.duration_s[i][j], approximate, source
                )
        start, end = self._places.get(a), self._places.get(b)
        if start is None or end is None:  # an id that is no candidate: the critic reports it
            return Hop(0.0, 0.0, "walk", approximate=True)
        points = [Point(lat=start.lat, lon=start.lon), Point(lat=end.lat, lon=end.lon)]
        estimate = fallback_matrix(points, NOT_IN_TABLES)
        return self._hop(
            estimate.distance_m[0][1], estimate.duration_s[0][1], True, estimate.source
        )

    def _hop(
        self, distance_m: float, driving_s: float, approximate: bool, source: SourceRef
    ) -> Hop:
        mode = leg_mode(self._transport, distance_m)
        minutes = travel_minutes(distance_m, driving_s, mode)
        return Hop(distance_m, minutes, mode, approximate, source)
