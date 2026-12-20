"""Hourly forecasts, with batching, caching and an automatic backup source.

Primary: Open-Meteo (free, no key, supports many locations per request). Its free tier is limited per
IP address and hosting platforms share IPs, so when it refuses (quota or outage) we fall back to
MET Norway's Locationforecast (free, no key, one location per request, global coverage).

All values are normalised to mph / inches per hour / UTC so they line up with the risk table in the brief.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Sequence

import requests
from django.conf import settings
from django.core.cache import cache

from ..errors import QuotaExceeded, UpstreamError

CHUNK_SIZE = 50  # Open-Meteo locations per request (keeps URLs short)
FORECAST_DAYS = 16  # Open-Meteo forecast horizon, counting today
CACHE_TTL = 30 * 60
BACKUP_TTL = 10 * 60  # backup data is cached briefly so the primary source is retried soon
PRIMARY_COOLDOWN = 10 * 60  # after a quota error, skip the primary source for this long
PRIMARY_DOWN_KEY = "wx:primary_down"
HOURLY = "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall,temperature_2m"

SOURCE_PRIMARY = "open-meteo"
SOURCE_BACKUP = "met.no"

LatLon = tuple[float, float]

logger = logging.getLogger(__name__)

# Open-Meteo's free tier counts every location as a call; keep our own concurrency low.
_outbound = threading.BoundedSemaphore(2)
RETRY_STATUSES = (429, 500, 502, 503, 504)
ATTEMPTS = 3
USER_AGENT = "weather-aware-truck-routing/1.0 (take-home project)"
BACKUP_WORKERS = 10  # MET Norway allows up to 20 requests/second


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
    source: str = SOURCE_PRIMARY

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


# --- Primary: Open-Meteo ----------------------------------------------------------------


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
                last_error = f"The free weather service is rate-limiting requests ({reason or 'HTTP 429'})."
                if "hourly" in reason.lower() or "daily" in reason.lower():
                    raise QuotaExceeded(last_error)  # waiting a couple of seconds can't clear this
            else:
                last_error = f"The weather service is temporarily unavailable (HTTP {response.status_code})."
        if attempt < ATTEMPTS - 1:
            time.sleep(0.8 * (attempt + 1))
    raise UpstreamError(last_error)


def _fetch_openmeteo(points: Sequence[LatLon], start_date: date, end_date: date) -> list[HourlySeries]:
    chunks = [list(points[i : i + CHUNK_SIZE]) for i in range(0, len(points), CHUNK_SIZE)]
    with ThreadPoolExecutor(max_workers=min(2, len(chunks))) as pool:
        results = list(pool.map(lambda c: _fetch_chunk(c, start_date, end_date), chunks))
    return [series for chunk_result in results for series in chunk_result]


# --- Backup: MET Norway ------------------------------------------------------------------

MS_TO_MPH = 2.236936
MM_PER_INCH = 25.4
SNOW_BELOW_C = 1.0  # precipitation at or below this air temperature is treated as snow
SNOW_RATIO = 10.0  # inches of snow per inch of liquid water: the usual rule of thumb


def _metno_to_series(timeseries: list[dict], window_start: datetime, window_end: datetime) -> HourlySeries:
    """Resample MET Norway's irregular timeseries (hourly, then 6-hourly) to hourly values.

    MET Norway reports liquid-equivalent precipitation but not snowfall, so snow is estimated from
    the air temperature. Gusts aren't in the compact feed, so the gust value repeats the wind speed.
    """
    rows: list[tuple[datetime, float, float, float]] = []
    for item in timeseries:
        try:
            when = datetime.strptime(item["time"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            data = item["data"]
            details = data["instant"]["details"]
            wind_ms, temp_c = float(details["wind_speed"]), float(details["air_temperature"])
        except (KeyError, TypeError, ValueError):
            continue
        mm = 0.0
        if "next_1_hours" in data:
            mm = float((data["next_1_hours"].get("details") or {}).get("precipitation_amount", 0.0))
        elif "next_6_hours" in data:
            mm = float((data["next_6_hours"].get("details") or {}).get("precipitation_amount", 0.0)) / 6
        rows.append((when, wind_ms, temp_c, mm))
    if not rows:
        raise UpstreamError("The backup weather source returned no forecast data.")
    rows.sort()

    last_time = max(rows[-1][0], window_start)
    hours = int((min(window_end, last_time) - window_start).total_seconds() // 3600) + 1
    wind, gust, rain, snow, temp = [], [], [], [], []
    idx = 0
    for h in range(max(hours, 1)):
        t = window_start + timedelta(hours=h)
        while idx + 1 < len(rows) and rows[idx + 1][0] <= t:
            idx += 1
        _, wind_ms, temp_c, mm = rows[idx]
        liquid_in = mm / MM_PER_INCH
        is_snow = temp_c <= SNOW_BELOW_C
        mph = wind_ms * MS_TO_MPH
        wind.append(mph)
        gust.append(mph)
        rain.append(0.0 if is_snow else liquid_in)
        snow.append(liquid_in * SNOW_RATIO if is_snow else 0.0)
        temp.append(temp_c * 9 / 5 + 32)
    return HourlySeries(window_start, wind, gust, rain, snow, temp, source=SOURCE_BACKUP)


def _fetch_metno_point(point: LatLon, window_start: datetime, window_end: datetime) -> HourlySeries:
    lat, lon = point
    last_status = None
    for attempt in range(2):
        try:
            response = requests.get(
                settings.METNO_URL,
                params={"lat": f"{lat:.4f}", "lon": f"{lon:.4f}"},
                headers={"User-Agent": settings.METNO_USER_AGENT},
                timeout=(5, 20),
            )
        except requests.RequestException as exc:
            raise UpstreamError("Could not reach the backup weather source.") from exc
        last_status = response.status_code
        if response.status_code == 200:
            try:
                timeseries = response.json()["properties"]["timeseries"]
            except (ValueError, KeyError, TypeError) as exc:
                raise UpstreamError("The backup weather source returned unexpected data.") from exc
            return _metno_to_series(timeseries, window_start, window_end)
        if response.status_code in (429, 503) and attempt == 0:
            time.sleep(1.0)
            continue
        break
    raise UpstreamError(f"The backup weather source returned HTTP {last_status}.")


def _fetch_metno(points: Sequence[LatLon], window_start: datetime, window_end: datetime) -> list[HourlySeries]:
    with ThreadPoolExecutor(max_workers=min(BACKUP_WORKERS, len(points))) as pool:
        return list(pool.map(lambda p: _fetch_metno_point(p, window_start, window_end), points))


# --- Public API --------------------------------------------------------------------------


def _fetch_missing(
    missing: Sequence[LatLon], start_date: date, end_date: date, window_start: datetime, window_end: datetime
) -> tuple[list[HourlySeries], int]:
    """Fetch forecasts for uncached points. Returns (series, cache TTL)."""
    skip_message = cache.get(PRIMARY_DOWN_KEY)
    primary_error: UpstreamError | None = None
    if skip_message:
        primary_error = QuotaExceeded(str(skip_message))
    else:
        try:
            return _fetch_openmeteo(missing, start_date, end_date), CACHE_TTL
        except QuotaExceeded as exc:
            cache.set(PRIMARY_DOWN_KEY, str(exc), PRIMARY_COOLDOWN)
            primary_error = exc
        except UpstreamError as exc:
            primary_error = exc

    if not settings.WEATHER_FALLBACK:
        raise primary_error
    logger.warning("Using the MET Norway backup: %s", primary_error)
    try:
        return _fetch_metno(missing, window_start, window_end), BACKUP_TTL
    except UpstreamError as backup_error:
        raise UpstreamError(f"{primary_error} The backup weather source also failed: {backup_error}") from backup_error


def fetch_hourly(points: Sequence[LatLon], start: datetime, end: datetime) -> list[HourlySeries]:
    """Hourly forecast series for each point (same order as `points`) covering [start, end]."""
    today = datetime.now(timezone.utc).date()
    horizon = today + timedelta(days=FORECAST_DAYS - 1)
    start_date = min(start.astimezone(timezone.utc).date(), horizon)
    end_date = min(max(end.astimezone(timezone.utc).date(), start_date), horizon)
    window_start = datetime.combine(start_date, dtime(0), tzinfo=timezone.utc)
    window_end = datetime.combine(end_date, dtime(23), tzinfo=timezone.utc)

    rounded = [_round_point(p) for p in points]
    unique = list(dict.fromkeys(rounded))  # preserves order, drops duplicates

    def key(p: LatLon) -> str:
        return f"wx:{p[0]:.2f}:{p[1]:.2f}:{start_date}:{end_date}"

    found = cache.get_many([key(p) for p in unique])
    missing = [p for p in unique if key(p) not in found]
    if missing:
        series, ttl = _fetch_missing(missing, start_date, end_date, window_start, window_end)
        fresh = {key(p): s for p, s in zip(missing, series)}
        cache.set_many(fresh, ttl)
        found.update(fresh)

    return [found[key(p)] for p in rounded]


def probe() -> dict:
    """One real, uncached Open-Meteo request, for diagnosing a deployment (see /api/health/weather/)."""
    today = datetime.now(timezone.utc).date()
    started = time.monotonic()
    try:
        _fetch_chunk([(35.0, -100.0)], today, today)
        ok, message = True, "Open-Meteo responded normally."
    except UpstreamError as exc:
        ok, message = False, str(exc)
    return {
        "ok": ok,
        "message": message,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
        "backup_enabled": settings.WEATHER_FALLBACK,
    }
