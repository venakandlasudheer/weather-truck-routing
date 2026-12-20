"""Hourly risk grid for the heatmap: every corridor point x 49 hours (0-48h after departure)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Sequence

from .analysis import iso
from .risk import assess
from .weather import SOURCE_PRIMARY, fetch_hourly, hour_floor

HOURS = 49  # offsets 0..48 inclusive


def build_heatmap(points: Sequence[Sequence[float]], departure: datetime, load_weight_lb: float) -> dict:
    start = hour_floor(departure)
    coords = [(p[0], p[1]) for p in points]
    series = fetch_hourly(coords, start, start + timedelta(hours=HOURS - 1))

    out = []
    for (lat, lon), hourly in zip(coords, series):
        level, wind, rain, snow = [], [], [], []
        for h in range(HOURS):
            s = hourly.sample(start + timedelta(hours=h))
            level.append(int(assess(s.wind_mph, s.rain_in_hr, s.snow_in_hr, load_weight_lb).level))
            wind.append(round(s.wind_mph, 1))
            rain.append(round(s.rain_in_hr, 2))
            snow.append(round(s.snow_in_hr, 2))
        out.append({"lat": lat, "lon": lon, "level": level, "wind": wind, "rain": rain, "snow": snow})
    source = SOURCE_PRIMARY if all(s.source == SOURCE_PRIMARY for s in series) else "met.no"
    return {"start": iso(start), "hours": HOURS, "source": source, "points": out}
