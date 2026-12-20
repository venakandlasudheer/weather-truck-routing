"""Trip analysis: routes -> checkpoints with ETAs -> weather at each ETA -> risk -> ranking."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from django.conf import settings

from . import corridor
from .geometry import Coord, RoutePath, sample_miles, simplify
from .mapbox import Place
from .risk import Assessment, Candidate, Risk, assess, attribute_miles, explain_choice, rank_key, summarize
from .demo_weather import SOURCE_DEMO, fetch_demo_hourly
from .route_finder import find_routes
from .weather import SOURCE_PRIMARY, HourlySeries, WeatherSample, fetch_hourly, hour_floor

ROUTE_NAMES = "ABCDEFG"
SEGMENT_SIMPLIFY_DEG = 0.0004  # ~45 m: invisible on the map, ~10x fewer vertices


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class CheckpointPlan:
    index: int
    mile: float
    lat: float
    lon: float
    eta: datetime


def plan_checkpoints(path: RoutePath, departure: datetime, interval_miles: float) -> list[CheckpointPlan]:
    plans = []
    for i, mile in enumerate(sample_miles(path.total_miles, interval_miles)):
        point = path.at(mile)
        plans.append(
            CheckpointPlan(i, mile, point.lat, point.lon, departure + timedelta(seconds=point.seconds))
        )
    return plans


def _checkpoint_dict(plan: CheckpointPlan, sample: WeatherSample, result: Assessment) -> dict:
    return {
        "index": plan.index,
        "mile": round(plan.mile, 1),
        "lat": round(plan.lat, 5),
        "lon": round(plan.lon, 5),
        "eta": iso(plan.eta),
        "level": int(result.level),
        "level_name": result.level.label,
        "wind_mph": round(sample.wind_mph, 1),
        "gust_mph": round(sample.gust_mph, 1),
        "rain_in_hr": round(sample.rain_in_hr, 2),
        "snow_in_hr": round(sample.snow_in_hr, 2),
        "temp_f": round(sample.temp_f),
        "drivers": list(result.drivers),
        "forecast_clamped": sample.clamped,
    }


def _risk_segments(path: RoutePath, markers: list[float], levels: list[Risk]) -> list[dict]:
    """Route polyline cut into runs of equal risk, for drawing the route in risk colours."""
    edges = [0.0] + [(a + b) / 2 for a, b in zip(markers, markers[1:])] + [path.total_miles]
    runs: list[tuple[Risk, list[Coord]]] = []
    for level, start, end in zip(levels, edges, edges[1:]):
        coords = path.slice(start, end)
        if runs and runs[-1][0] == level:
            runs[-1][1].extend(coords[1:])
        else:
            runs.append((level, coords))
    return [
        {"level": int(level), "coordinates": [[round(x, 5), round(y, 5)] for x, y in simplify(c, SEGMENT_SIMPLIFY_DEG)]}
        for level, c in runs
    ]


def _worst_checkpoint(checkpoints: list[dict]) -> dict | None:
    worst = max(checkpoints, key=lambda c: (c["level"], -c["index"]))
    if worst["level"] == 0:
        return None
    return {key: worst[key] for key in ("mile", "eta", "level", "level_name", "drivers")}


def analyze(
    origin: Place,
    destination: Place,
    departure: datetime,
    load_weight_lb: float,
    interval_miles: int,
    weather_mode: str = "live",
) -> dict:
    paths = find_routes(origin, destination)
    plans = [plan_checkpoints(p, departure, interval_miles) for p in paths]

    # One batched forecast request covers every checkpoint of every route.
    flat = [(cp.lat, cp.lon) for plan in plans for cp in plan]
    latest_eta = max(cp.eta for plan in plans for cp in plan)
    fetcher = fetch_demo_hourly if weather_mode == "demo" else fetch_hourly
    series: list[HourlySeries] = fetcher(flat, hour_floor(departure), latest_eta + timedelta(hours=1))

    warnings: list[str] = []
    if any(s.source == SOURCE_DEMO for s in series):
        warnings.append(
            "Demo mode: the weather is a simulated storm over Texas, Kansas and Colorado, not a real forecast. "
            "Use Dallas to Denver to see it."
        )
    elif any(s.source != SOURCE_PRIMARY for s in series):
        warnings.append(
            "The main weather service is over its free quota, so this forecast comes from the backup source "
            "(MET Norway). Snow is estimated from temperature, and gusts aren't available."
        )
    if len(paths) < 3:
        warnings.append(
            f"Only {len(paths)} distinct route{'s' if len(paths) != 1 else ''} could be found for this trip."
        )

    routes: list[dict] = []
    candidates: list[Candidate] = []
    cursor = 0
    for i, (path, plan) in enumerate(zip(paths, plans)):
        name = f"Route {ROUTE_NAMES[i]}"
        checkpoints, levels = [], []
        for cp in plan:
            sample = series[cursor].sample(cp.eta)
            cursor += 1
            result = assess(sample.wind_mph, sample.rain_in_hr, sample.snow_in_hr, load_weight_lb)
            checkpoints.append(_checkpoint_dict(cp, sample, result))
            levels.append(result.level)

        markers = [cp.mile for cp in plan]
        summary = summarize(levels, attribute_miles(markers, path.total_miles))
        duration_min = path.total_seconds / 60
        candidates.append(Candidate(name, summary, duration_min))

        routes.append(
            {
                "id": f"r{i + 1}",
                "name": name,
                "distance_miles": round(path.total_miles, 1),
                "duration_minutes": round(duration_min),
                "departure": iso(departure),
                "arrival": iso(departure + timedelta(seconds=path.total_seconds)),
                "summary": {
                    "miles_by_level": {r.name: round(m, 1) for r, m in summary.miles_by_level.items()},
                    "avg_risk": round(summary.avg_risk, 2),
                    "max_level": int(summary.max_level),
                    "blocked": summary.blocked,
                    "worst": _worst_checkpoint(checkpoints),
                },
                "segments": _risk_segments(path, markers, levels),
                "checkpoints": checkpoints,
            }
        )

    if any(cp["forecast_clamped"] for r in routes for cp in r["checkpoints"]):
        warnings.append(
            "The forecast doesn't extend to every arrival time; the nearest available forecast hour was used there."
        )

    tol = settings.RANK_TOLERANCE_MILES
    order = sorted(range(len(routes)), key=lambda i: rank_key(candidates[i], tol))
    for rank, idx in enumerate(order, start=1):
        routes[idx]["rank"] = rank
        routes[idx]["recommended"] = rank == 1
    routes_ranked = [routes[i] for i in order]

    best = candidates[order[0]]
    runner_up = candidates[order[1]] if len(order) > 1 else None
    fastest = min(candidates, key=lambda c: c.duration_min)
    for route, cand in zip(routes, candidates):
        route["fastest"] = cand is fastest

    reasons = [r for r in [explain_choice(best, runner_up, tol)] if r]
    if best is not fastest:
        extra = round(best.duration_min - fastest.duration_min)
        reasons.append(f"Trade-off: {extra} min longer than {fastest.name}, the fastest option.")
    if all(c.summary.blocked for c in candidates):
        headline = "Every route crosses a No Travel stretch at this departure time."
        reasons.append("Consider delaying departure or using the forecast heatmap to find a clearer window.")
    elif best.summary.blocked:
        headline = f"{best.name} is the least bad option, but it still crosses a No Travel stretch."
    else:
        headline = f"{best.name} is the safest route for this trip."

    return {
        "meta": {
            "departure": iso(departure),
            "interval_miles": interval_miles,
            "load_weight_lb": load_weight_lb,
            "weather_mode": weather_mode,
            "warnings": warnings,
        },
        "origin": {"lat": origin.lat, "lon": origin.lon, "label": origin.label},
        "destination": {"lat": destination.lat, "lon": destination.lon, "label": destination.label},
        "routes": routes_ranked,
        "recommendation": {
            "route_id": routes[order[0]]["id"],
            "blocked": best.summary.blocked,
            "headline": headline,
            "reasons": reasons,
        },
        "corridor": corridor.corridor_points(paths),
    }
