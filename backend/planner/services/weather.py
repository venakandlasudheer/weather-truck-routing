"""Hourly forecasts from Open-Meteo (free, no API key) with batching and caching.

All requests ask for mph / inches / UTC so the values line up with the risk table in the brief.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Sequence

import requests
from django.conf import settings
from django.core.cache import cache

from ..errors import UpstreamError

CHUNK_SIZE = 50  # locations per request (keeps URLs short)
FORECAST_DAYS = 16  # Open-Meteo forecast horizon, counting today
CACHE_TTL = 30 * 60
HOURLY = "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall,temperature_2m"

LatLon = tuple[float, float]

logger = logging.getLogger(__name__)

# Open-Meteo's free tier is limited per IP address (and each location counts as one call), and hosting
# platforms share IPs between customers. Keep our own concurrency low and say clearly when we're throttled.
_outbound = threading.BoundedSemaphore(2)
RETRY_STATUSES = (429, 500, 502, 503, 504)
ATTEMPTS = 3
USER_AGENT = "weather-aware-truck-routing/1.0 (take-home project)"


@dataclass(frozen=True)
class WeatherSample:
    wind_mph: float
    gust_mph: float
    rain_in_hr: float
    snow_in_hr: float
    temp_f: float
    clamped: bool  # requested time was outside the forecast window; nearest available hour used


@dataclass(frozen=True)
class HourlySeries:
    start: datetime  # UTC, first hour in the arrays
    wind: list[float]
    gust: list[float]
    rain: list[float]
    snow: list[float]
    temp: list[float]

    def sample(self, when: datetime) -> WeatherSample:
        offset_hours = (when - self.start).total_seconds() / 3600
        wanted = math.floor(offset_hours + 0.5)  # nearest hour
        idx = min(max(wanted, 0), len(self.wind) - 1)
        return WeatherSample(
            wind_mph=self.wind[idx],
            gust_mph=self.gust[idx],
            rain_in_hr=self.rain[idx],
            snow_in_hr=self.snow[idx],
            temp_f=self.temp[idx],
            clamped=idx != wanted,
        )


def hour_floor(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def _round_point(point: LatLon) -> LatLon:
    # 0.01 deg (~0.7 mi) is finer than the forecast grid, and lets nearby requests share cache entries.
    return (round(point[0], 2), round(point[1], 2))


def _parse(block: dict) -> HourlySeries:
    hourly = block["hourly"]
    times = hourly["time"]
    start = datetime.strptime(times[0], "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)

    def col(name: str) -> list[float]:
        return [float(v) if v is not None else 0.0 for v in hourly[name]]

    rain = [r + s for r, s in zip(col("rain"), col("showers"))]  # showers are rain too
    return HourlySeries(
        start=start,
        wind=col("wind_speed_10m"),
        gust=col("wind_gusts_10m"),
        rain=rain,
        snow=col("snowfall"),
        temp=col("temperature_2m"),
    )


def _reason(response: requests.Response) -> str:
    try:
        return str(response.json().get("reason", "")).strip()
    except (ValueError, AttributeError):
        return response.text[:160].strip()


def _fetch_chunk(points: Sequence[LatLon], start_date: date, end_date: date) -> list[HourlySeries]:
    params = {
        "latitude": ",".join(f"{lat:.2f}" for lat, _ in points),
        "longitude": ",".join(f"{lon:.2f}" for _, lon in points),
        "hourly": HOURLY,
        "wind_speed_unit": "mph",
        "temperature_unit": "fahrenheit",
        "precipitation_unit": "inch",
        "timezone": "UTC",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
    }
    if settings.OPEN_METEO_API_KEY:
        params["apikey"] = settings.OPEN_METEO_API_KEY

    last_error = "The weather service is unavailable."
    for attempt in range(ATTEMPTS):
        try:
            with _outbound:
                response = requests.get(
                    settings.OPEN_METEO_URL, params=params, timeout=(5, 30), headers={"User-Agent": USER_AGENT}
                )
        except requests.RequestException as exc:
            logger.warning("Open-Meteo request failed: %s", exc)
            last_error = "Could not reach the weather service."
        else:
            if response.status_code == 200:
                data = response.json()
                blocks = data if isinstance(data, list) else [data]  # single location returns an object
                if len(blocks) != len(points):
                    raise UpstreamError("Weather service returned an unexpected number of locations.")
                return [_parse(b) for b in blocks]

            reason = _reason(response)
            logger.warning("Open-Meteo HTTP %s: %s", response.status_code, reason)
            if response.status_code not in RETRY_STATUSES:
                raise UpstreamError(f"Weather service error: {reason or response.status_code}")
            if response.status_code == 429:
                last_error = f"The free weather service is rate-limiting requests ({reason or 'HTTP 429'}). Please try again later."
                if "hourly" in reason.lower() or "daily" in reason.lower():
                    break  # waiting a couple of seconds can't clear an hourly/daily limit
            else:
                last_error = f"The weather service is temporarily unavailable (HTTP {response.status_code}). Please try again shortly."
        if attempt < ATTEMPTS - 1:
            time.sleep(0.8 * (attempt + 1))
    raise UpstreamError(last_error)


def probe() -> dict:
    """One real, uncached Open-Meteo request, for diagnosing a deployment (see /api/health/weather/)."""
    today = datetime.now(timezone.utc).date()
    started = time.monotonic()
    try:
        _fetch_chunk([(35.0, -100.0)], today, today)
        ok, message = True, "Open-Meteo responded normally."
    except UpstreamError as exc:
        ok, message = False, str(exc)
    return {"ok": ok, "message": message, "elapsed_ms": round((time.monotonic() - started) * 1000)}


def fetch_hourly(points: Sequence[LatLon], start: datetime, end: datetime) -> list[HourlySeries]:
    """Hourly forecast series for each point (same order as `points`) covering [start, end]."""
    today = datetime.now(timezone.utc).date()
    horizon = today + timedelta(days=FORECAST_DAYS - 1)
    start_date = min(start.astimezone(timezone.utc).date(), horizon)
    end_date = min(max(end.astimezone(timezone.utc).date(), start_date), horizon)

    rounded = [_round_point(p) for p in points]
    unique = list(dict.fromkeys(rounded))  # preserves order, drops duplicates

    def key(p: LatLon) -> str:
        return f"om:{p[0]:.2f}:{p[1]:.2f}:{start_date}:{end_date}"

    found = cache.get_many([key(p) for p in unique])
    missing = [p for p in unique if key(p) not in found]

    chunks = [missing[i : i + CHUNK_SIZE] for i in range(0, len(missing), CHUNK_SIZE)]
    if chunks:
        with ThreadPoolExecutor(max_workers=min(2, len(chunks))) as pool:
            results = list(pool.map(lambda c: _fetch_chunk(c, start_date, end_date), chunks))
        fresh = {key(p): series for chunk, res in zip(chunks, results) for p, series in zip(chunk, res)}
        cache.set_many(fresh, CACHE_TTL)
        found.update(fresh)

    return [found[key(p)] for p in rounded]
