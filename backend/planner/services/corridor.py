"""Sample points around the routes for the weather heatmap.

Heatmaps need area coverage, not just points on the road, so each sample on a route also gets
a point to either side. Nearby samples (including from different routes) are merged into grid cells.
"""
from __future__ import annotations

from typing import Sequence

from .geometry import RoutePath, bearing_degrees, offset_point, sample_miles

LatLon = list[float]


def corridor_points(
    paths: Sequence[RoutePath],
    step_miles: float = 40.0,
    buffer_miles: float = 12.0,
    max_points: int = 220,
    cell_deg: float = 0.15,
) -> list[LatLon]:
    step = step_miles
    while True:
        cells: dict[tuple[int, int], tuple[float, float]] = {}
        for path in paths:
            for mile in sample_miles(path.total_miles, step):
                centre = path.at(mile)
                before, after = path.at(max(mile - 1, 0)), path.at(min(mile + 1, path.total_miles))
                heading = bearing_degrees((before.lon, before.lat), (after.lon, after.lat))
                samples = [
                    (centre.lon, centre.lat),
                    offset_point((centre.lon, centre.lat), heading + 90, buffer_miles),
                    offset_point((centre.lon, centre.lat), heading - 90, buffer_miles),
                ]
                for lon, lat in samples:
                    cells.setdefault((round(lat / cell_deg), round(lon / cell_deg)), (lat, lon))
        if len(cells) <= max_points:
            return [[round(lat, 3), round(lon, 3)] for lat, lon in cells.values()]
        step *= 1.3  # very long trips: coarser sampling keeps the payload and forecast calls bounded
