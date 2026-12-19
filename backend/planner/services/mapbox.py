"""Thin Mapbox client: forward geocoding (v6) and the Directions API."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from ..errors import ConfigError, NoRouteError, UpstreamError

BASE_URL = "https://api.mapbox.com"
TIMEOUT = (5, 30)  # connect, read
GEOCODE_TTL = 24 * 3600
DIRECTIONS_TTL = 15 * 60


@dataclass(frozen=True)
class Place:
    lat: float
    lon: float
    label: str = ""


@dataclass(frozen=True)
class RawRoute:
    coords: list[tuple[float, float]]  # (lon, lat)
    distance_m: float
    duration_s: float
    segment_durations: list[float] | None  # per polyline segment, when Mapbox provides them


def _token() -> str:
    if not settings.MAPBOX_TOKEN:
        raise ConfigError("MAPBOX_TOKEN is not configured on the server.")
    return settings.MAPBOX_TOKEN


def _get_json(url: str, params: dict) -> dict:
    try:
        response = requests.get(url, params={**params, "access_token": _token()}, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise UpstreamError("Could not reach Mapbox. Please try again.") from exc

    if response.status_code == 401:
        raise ConfigError("Mapbox rejected the server's access token.")
    if response.status_code == 429:
        raise UpstreamError("Mapbox rate limit reached. Please try again in a moment.")
    if response.status_code == 422:
        message = _safe_message(response) or "Mapbox could not route between those locations."
        raise NoRouteError(message)
    if response.status_code >= 400:
        raise UpstreamError(f"Mapbox returned HTTP {response.status_code}.")
    try:
        return response.json()
    except ValueError as exc:
        raise UpstreamError("Mapbox returned an unreadable response.") from exc


def _safe_message(response: requests.Response) -> str:
    try:
        return str(response.json().get("message", ""))
    except ValueError:
        return ""


def _cache_key(prefix: str, *parts: object) -> str:
    return f"{prefix}:{hashlib.sha1('|'.join(map(str, parts)).encode()).hexdigest()}"


def geocode(query: str, limit: int = 5) -> list[Place]:
    query = query.strip()
    key = _cache_key("geocode", query.lower(), limit, settings.GEOCODE_COUNTRY)
    cached = cache.get(key)
    if cached is not None:
        return cached

    data = _get_json(
        f"{BASE_URL}/search/geocode/v6/forward",
        {"q": query, "limit": limit, "autocomplete": "true", "country": settings.GEOCODE_COUNTRY},
    )
    places: list[Place] = []
    for feature in data.get("features", []):
        try:
            lon, lat = feature["geometry"]["coordinates"]
        except (KeyError, TypeError, ValueError):
            continue
        props = feature.get("properties", {})
        name = props.get("name_preferred") or props.get("name") or ""
        label = props.get("full_address") or ", ".join(p for p in (name, props.get("place_formatted")) if p)
        places.append(Place(lat=float(lat), lon=float(lon), label=label or f"{lat:.4f}, {lon:.4f}"))

    cache.set(key, places, GEOCODE_TTL)
    return places


def fetch_directions(
    origin: Place, destination: Place, via: tuple[float, float] | None = None, alternatives: bool = True
) -> list[RawRoute]:
    """Driving routes origin -> (via) -> destination. `via` is (lon, lat).

    Mapbox only allows `alternatives` on two-waypoint requests.
    """
    stops = [(origin.lon, origin.lat)] + ([via] if via else []) + [(destination.lon, destination.lat)]
    path = ";".join(f"{lon:.5f},{lat:.5f}" for lon, lat in stops)
    use_alternatives = alternatives and via is None

    key = _cache_key("directions", path, use_alternatives)
    cached = cache.get(key)
    if cached is not None:
        return cached

    data = _get_json(
        f"{BASE_URL}/directions/v5/mapbox/driving/{path}",
        {
            "alternatives": "true" if use_alternatives else "false",
            "geometries": "geojson",
            "overview": "full",
            "annotations": "duration",
        },
    )
    if data.get("code") != "Ok" or not data.get("routes"):
        raise NoRouteError(data.get("message") or "No drivable route was found between those locations.")

    routes = [_parse_route(r) for r in data["routes"]]
    cache.set(key, routes, DIRECTIONS_TTL)
    return routes


def _parse_route(route: dict) -> RawRoute:
    coords = [(float(x), float(y)) for x, y in route["geometry"]["coordinates"]]
    durations: list[float] | None = []
    for leg in route.get("legs", []):
        annotated = (leg.get("annotation") or {}).get("duration")
        if annotated is None:
            durations = None
            break
        durations.extend(float(d) for d in annotated)
    if durations is not None and len(durations) != len(coords) - 1:
        durations = None  # misaligned with the geometry; fall back to distance-proportional timing
    return RawRoute(
        coords=coords,
        distance_m=float(route["distance"]),
        duration_s=float(route["duration"]),
        segment_durations=durations,
    )
