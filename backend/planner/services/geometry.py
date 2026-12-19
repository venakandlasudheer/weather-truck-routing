"""Geometry helpers: distances along a route, interpolation of position/time, checkpoints."""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from typing import Sequence

EARTH_RADIUS_MILES = 3958.7613
METERS_PER_MILE = 1609.344

Coord = tuple[float, float]  # (lon, lat) - GeoJSON order


def haversine_miles(a: Coord, b: Coord) -> float:
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(h)))


def bearing_degrees(a: Coord, b: Coord) -> float:
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    y = math.sin(lon2 - lon1) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def offset_point(origin: Coord, bearing: float, miles: float) -> Coord:
    """Point `miles` away from `origin` along a great circle at `bearing` degrees."""
    lon1, lat1 = map(math.radians, origin)
    brg = math.radians(bearing)
    d = miles / EARTH_RADIUS_MILES
    lat2 = math.asin(math.sin(lat1) * math.cos(d) + math.cos(lat1) * math.sin(d) * math.cos(brg))
    lon2 = lon1 + math.atan2(
        math.sin(brg) * math.sin(d) * math.cos(lat1), math.cos(d) - math.sin(lat1) * math.sin(lat2)
    )
    return (math.degrees(lon2), math.degrees(lat2))


@dataclass(frozen=True)
class PathPoint:
    lon: float
    lat: float
    seconds: float  # driving time elapsed since the start of the route


class RoutePath:
    """A route polyline with cumulative miles and cumulative driving seconds per vertex."""

    def __init__(self, coords: Sequence[Coord], cum_miles: Sequence[float], cum_seconds: Sequence[float]):
        self.coords = list(coords)
        self.cum_miles = list(cum_miles)
        self.cum_seconds = list(cum_seconds)

    @classmethod
    def build(
        cls,
        coords: Sequence[Coord],
        distance_m: float,
        duration_s: float,
        segment_durations: Sequence[float] | None = None,
        duration_factor: float = 1.0,
    ) -> "RoutePath":
        """Distances come from the polyline, scaled to the router's reported total.

        Time is distributed using the router's per-segment durations when they line up with the
        geometry (so slow urban stretches take longer than highway), otherwise proportionally to distance.
        """
        if len(coords) < 2:
            raise ValueError("A route needs at least two coordinates.")

        raw = [0.0]
        for a, b in zip(coords, coords[1:]):
            raw.append(raw[-1] + haversine_miles(a, b))
        total_miles = distance_m / METERS_PER_MILE
        scale = total_miles / raw[-1] if raw[-1] > 0 else 0.0
        cum_miles = [m * scale for m in raw]

        total_seconds = duration_s * duration_factor
        if segment_durations and len(segment_durations) == len(coords) - 1 and sum(segment_durations) > 0:
            acc = [0.0]
            for d in segment_durations:
                acc.append(acc[-1] + d)
            k = total_seconds / acc[-1]
            cum_seconds = [t * k for t in acc]
        else:
            denom = cum_miles[-1] or 1.0
            cum_seconds = [total_seconds * (m / denom) for m in cum_miles]
        return cls(coords, cum_miles, cum_seconds)

    @property
    def total_miles(self) -> float:
        return self.cum_miles[-1]

    @property
    def total_seconds(self) -> float:
        return self.cum_seconds[-1]

    def _locate(self, mile: float) -> tuple[int, float]:
        m = min(max(mile, 0.0), self.total_miles)
        i = max(min(bisect_right(self.cum_miles, m) - 1, len(self.coords) - 2), 0)
        span = self.cum_miles[i + 1] - self.cum_miles[i]
        return i, ((m - self.cum_miles[i]) / span if span > 0 else 0.0)

    def at(self, mile: float) -> PathPoint:
        i, f = self._locate(mile)
        (x1, y1), (x2, y2) = self.coords[i], self.coords[i + 1]
        t1, t2 = self.cum_seconds[i], self.cum_seconds[i + 1]
        return PathPoint(lon=x1 + (x2 - x1) * f, lat=y1 + (y2 - y1) * f, seconds=t1 + (t2 - t1) * f)

    def slice(self, start_mile: float, end_mile: float) -> list[Coord]:
        """Polyline between two mile markers, including interpolated end points."""
        start = min(max(start_mile, 0.0), self.total_miles)
        end = min(max(end_mile, start), self.total_miles)
        first, last = self.at(start), self.at(end)
        lo = bisect_right(self.cum_miles, start)
        hi = bisect_left(self.cum_miles, end)
        return [(first.lon, first.lat), *self.coords[lo:hi], (last.lon, last.lat)]

    def sample(self, count: int) -> list[Coord]:
        count = max(count, 2)
        step = self.total_miles / (count - 1)
        return [(p.lon, p.lat) for p in (self.at(i * step) for i in range(count))]


def sample_miles(total_miles: float, interval: float, min_gap: float = 1.0) -> list[float]:
    """0, interval, 2*interval ... and always the final mile; a stop within `min_gap` of the end is dropped."""
    marks = [0.0]
    k = 1
    while k * interval < total_miles - min_gap:
        marks.append(k * interval)
        k += 1
    marks.append(total_miles)
    return marks


def simplify(coords: Sequence[Coord], tolerance_deg: float) -> list[Coord]:
    """Douglas-Peucker (iterative, so very long routes can't hit the recursion limit)."""
    n = len(coords)
    if n < 3:
        return list(coords)
    tol2 = tolerance_deg**2
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        s, e = stack.pop()
        (x1, y1), (x2, y2) = coords[s], coords[e]
        dx, dy = x2 - x1, y2 - y1
        denom = dx * dx + dy * dy
        worst, worst_i = -1.0, -1
        for i in range(s + 1, e):
            x, y = coords[i]
            if denom == 0:
                d2 = (x - x1) ** 2 + (y - y1) ** 2
            else:
                t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / denom))
                d2 = (x - (x1 + t * dx)) ** 2 + (y - (y1 + t * dy)) ** 2
            if d2 > worst:
                worst, worst_i = d2, i
        if worst > tol2:
            keep[worst_i] = True
            stack.append((s, worst_i))
            stack.append((worst_i, e))
    return [c for c, k in zip(coords, keep) if k]
