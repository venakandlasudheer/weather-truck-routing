"""Find up to three genuinely different driving routes between two places.

1. Ask Mapbox for alternatives (it returns up to 2 besides the main route).
2. If fewer than 3 distinct routes come back - common on corridors with one obvious highway -
   force variety by routing through a waypoint offset to either side of the main route's midpoint.
3. Routes that mostly overlap an existing one (or are absurdly slower) are discarded.
"""
from __future__ import annotations

from django.conf import settings

from ..errors import NoRouteError
from .geometry import RoutePath, bearing_degrees, haversine_miles, offset_point
from .mapbox import Place, RawRoute, fetch_directions

WANT = 3
MAX_DETOUR_ATTEMPTS = 4
SIMILARITY_LIMIT = 0.90  # >= 90% shared path => same route
MAX_SLOWDOWN = 1.75  # a detour slower than this vs. the main route isn't a useful option


def to_path(raw: RawRoute) -> RoutePath:
    return RoutePath.build(
        raw.coords,
        raw.distance_m,
        raw.duration_s,
        raw.segment_durations,
        duration_factor=settings.TRUCK_DURATION_FACTOR,
    )


def route_similarity(a: RoutePath, b: RoutePath) -> float:
    """Share (0-1) of `a`'s sampled points that lie on `b`."""
    n = max(20, min(300, int(min(a.total_miles, b.total_miles) / 3)))
    sa, sb = a.sample(n), b.sample(n)
    tolerance = max(a.total_miles, b.total_miles) / n / 2 + 1.0
    close = sum(1 for p in sa if min(haversine_miles(p, q) for q in sb) <= tolerance)
    return close / len(sa)


def _is_distinct(candidate: RoutePath, existing: list[RoutePath]) -> bool:
    return all(route_similarity(candidate, other) < SIMILARITY_LIMIT for other in existing)


def _detour_waypoints(main: RoutePath) -> list[tuple[float, float]]:
    """Waypoints (lon, lat) offset from the route, alternating left/right, mid-route first."""
    offset = min(max(main.total_miles * 0.12, 6.0), 60.0)
    waypoints = []
    for fraction in (0.5, 0.35, 0.65):
        mile = main.total_miles * fraction
        before, after = main.at(max(mile - 2, 0)), main.at(min(mile + 2, main.total_miles))
        heading = bearing_degrees((before.lon, before.lat), (after.lon, after.lat))
        centre = main.at(mile)
        for turn in (90, -90):
            waypoints.append(offset_point((centre.lon, centre.lat), heading + turn, offset))
    return waypoints


def find_routes(origin: Place, destination: Place, want: int = WANT) -> list[RoutePath]:
    paths: list[RoutePath] = []
    for raw in fetch_directions(origin, destination, alternatives=True):
        candidate = to_path(raw)
        if _is_distinct(candidate, paths):
            paths.append(candidate)

    if not paths:
        raise NoRouteError("No drivable route was found between those locations.")

    attempts = 0
    for via in _detour_waypoints(paths[0]):
        if len(paths) >= want or attempts >= MAX_DETOUR_ATTEMPTS:
            break
        attempts += 1
        try:
            raws = fetch_directions(origin, destination, via=via, alternatives=False)
        except NoRouteError:
            continue
        for raw in raws:
            candidate = to_path(raw)
            if candidate.total_seconds <= paths[0].total_seconds * MAX_SLOWDOWN and _is_distinct(candidate, paths):
                paths.append(candidate)
    return paths[:want]
