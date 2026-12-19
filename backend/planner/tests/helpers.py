"""Shared builders for tests (no network)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from planner.services.geometry import METERS_PER_MILE, RoutePath, haversine_miles
from planner.services.weather import HourlySeries

DEPARTURE = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)


def densify(waypoints, per_leg=40):
    coords = []
    for (x1, y1), (x2, y2) in zip(waypoints, waypoints[1:]):
        for k in range(per_leg):
            f = k / per_leg
            coords.append((x1 + (x2 - x1) * f, y1 + (y2 - y1) * f))
    coords.append(waypoints[-1])
    return coords


def make_path(waypoints, mph=60.0) -> RoutePath:
    coords = densify(waypoints)
    miles = sum(haversine_miles(a, b) for a, b in zip(coords, coords[1:]))
    return RoutePath.build(coords, miles * METERS_PER_MILE, miles / mph * 3600)


def series(start: datetime, wind=lambda t: 5.0, rain=lambda t: 0.0, snow=lambda t: 0.0, hours=96) -> HourlySeries:
    """Hourly series starting at `start`; each variable is a function of the hour's datetime."""
    times = [start + timedelta(hours=h) for h in range(hours)]
    return HourlySeries(
        start=start,
        wind=[wind(t) for t in times],
        gust=[wind(t) * 1.4 for t in times],
        rain=[rain(t) for t in times],
        snow=[snow(t) for t in times],
        temp=[40.0] * hours,
    )


def midnight(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
