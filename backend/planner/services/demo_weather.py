"""A built-in, clearly labelled *simulated* storm for demos and walkthroughs.

Live weather can't be summoned on demand, so reviewers (and the Loom recording) may only ever see a
calm, all-green forecast. Selecting "demo" replaces the forecast with a deterministic storm system
over the Texas Panhandle, Kansas and the Colorado Rockies, tuned so a Dallas -> Denver trip
exercises every risk band and the load-weight rules. Nothing here is real weather, and every response
that uses it says so (`source == "demo"`).

Each cell is a Gaussian blob in space and time: a centre that drifts slowly, a radius in miles,
a time of peak (hours after the departure hour) and a duration.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Sequence

from .geometry import haversine_miles
from .weather import HourlySeries

SOURCE_DEMO = "demo"

BASE_WIND_MPH = 8.0
BASE_TEMP_F = 30.0


@dataclass(frozen=True)
class Cell:
    name: str
    lat: float
    lon: float
    radius_mi: float  # one standard deviation in space
    peak_hour: float  # hours after departure
    duration_h: float  # one standard deviation in time
    wind: float = 0.0  # mph added at the core, at the peak
    rain: float = 0.0  # in/hr at the core, at the peak
    snow: float = 0.0  # in/hr at the core, at the peak
    drift_lat: float = 0.0  # degrees per hour
    drift_lon: float = 0.0


CELLS = (
    # Gale-force wind over the Texas Panhandle: sweeps through every wind band up to No Travel.
    Cell("panhandle wind", 35.3, -101.8, radius_mi=85, peak_hour=7.0, duration_h=6.0, wind=52, drift_lon=0.12),
    # Heavy snow band over Kansas: Moderate at the edges, Severe-to-No Travel at the core.
    Cell("kansas snow", 37.9, -97.8, radius_mi=75, peak_hour=9.0, duration_h=8.0, snow=3.3, wind=22, drift_lon=0.10),
    # A rain band near Lubbock that adds Moderate/High rain on the southern route.
    Cell("south plains rain", 33.7, -101.6, radius_mi=65, peak_hour=4.0, duration_h=5.0, rain=0.42),
    # Mountain snow and wind near Denver later in the day, which every route has to finish through.
    Cell("rockies snow", 39.6, -105.2, radius_mi=70, peak_hour=15.0, duration_h=9.0, snow=1.5, wind=26),
)


def _intensity(cell: Cell, lat: float, lon: float, hour: float) -> float:
    centre = (cell.lon + cell.drift_lon * (hour - cell.peak_hour), cell.lat + cell.drift_lat * (hour - cell.peak_hour))
    distance = haversine_miles((lon, lat), centre)
    space = math.exp(-0.5 * (distance / cell.radius_mi) ** 2)
    time = math.exp(-0.5 * ((hour - cell.peak_hour) / cell.duration_h) ** 2)
    return space * time


def conditions(lat: float, lon: float, hour: float) -> tuple[float, float, float]:
    """(wind mph, rain in/hr, snow in/hr) at a place and `hour` hours after departure."""
    wind, rain, snow = BASE_WIND_MPH, 0.0, 0.0
    for cell in CELLS:
        k = _intensity(cell, lat, lon, hour)
        wind += cell.wind * k
        rain += cell.rain * k
        snow += cell.snow * k
    return wind, rain, snow


def fetch_demo_hourly(points: Sequence[tuple[float, float]], start: datetime, end: datetime) -> list[HourlySeries]:
    """Same contract as `weather.fetch_hourly`, but returns the simulated storm. `start` is hour 0."""
    hours = max(int((end - start).total_seconds() // 3600) + 1, 1)
    out = []
    for lat, lon in points:
        wind, rain, snow = [], [], []
        for h in range(hours):
            w, r, s = conditions(lat, lon, h)
            wind.append(w)
            rain.append(r)
            snow.append(s)
        temp = [BASE_TEMP_F - 6 * min(1.0, sn) for sn in snow]
        out.append(
            HourlySeries(
                start=start,
                wind=wind,
                gust=[w * 1.35 for w in wind],
                rain=rain,
                snow=snow,
                temp=temp,
                source=SOURCE_DEMO,
            )
        )
    return out
