"""Weather risk classification, load rules and route ranking.

This module is pure (no I/O, no Django) so every rule from the assessment brief can be
unit-tested directly. Judgment calls are called out in comments and in the README.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Callable, Sequence


class Risk(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").title()


@dataclass(frozen=True)
class Scale:
    """Lower bounds of each band for one weather variable.

    Bands from the brief overlap on their edges (e.g. rain "0.10-0.25" and "0.25-0.50").
    We resolve that conservatively: a band's lower bound belongs to the *higher* band.
    "No Travel" follows the brief's own operators: wind is ">= 55", rain/snow are "> 1.00" / "> 3.0".
    """

    moderate: float
    high: float
    severe: float
    no_travel: float
    no_travel_inclusive: bool

    def classify(self, value: float) -> Risk:
        if value > self.no_travel or (self.no_travel_inclusive and value == self.no_travel):
            return Risk.NO_TRAVEL
        if value >= self.severe:
            return Risk.SEVERE
        if value >= self.high:
            return Risk.HIGH
        if value >= self.moderate:
            return Risk.MODERATE
        return Risk.LOW


WIND = Scale(25, 35, 45, 55, no_travel_inclusive=True)  # mph
RAIN = Scale(0.10, 0.25, 0.50, 1.00, no_travel_inclusive=False)  # in/hr
SNOW = Scale(0.5, 1.0, 2.0, 3.0, no_travel_inclusive=False)  # in/hr

HEAVY_LOAD_WIND_LB = 40_000  # 35-44 mph + load above this -> at least Severe
NO_TRAVEL_WIND_LB = 30_000  # 45-54 mph + load above this -> No Travel


@dataclass(frozen=True)
class Assessment:
    level: Risk
    drivers: tuple[str, ...]  # what pushed the level up, for display


def _load_rule(wind_mph: float, load_lb: float) -> Risk:
    if wind_mph >= WIND.no_travel:
        return Risk.NO_TRAVEL  # any load (mirrors the brief; the WIND scale enforces this too)
    if wind_mph >= WIND.severe and load_lb > NO_TRAVEL_WIND_LB:
        return Risk.NO_TRAVEL
    if wind_mph >= WIND.high and load_lb > HEAVY_LOAD_WIND_LB:
        return Risk.SEVERE
    return Risk.LOW


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lb: float) -> Assessment:
    """Overall risk at one checkpoint = worst of wind / rain / snow, raised by the load rules."""
    by_factor = {
        "wind": WIND.classify(wind_mph),
        "rain": RAIN.classify(rain_in_hr),
        "snow": SNOW.classify(snow_in_hr),
    }
    load_level = _load_rule(wind_mph, load_lb)
    level = max(max(by_factor.values()), load_level)

    drivers = [name for name, lv in by_factor.items() if lv == level and lv > Risk.LOW]
    if load_level == level and load_level > by_factor["wind"]:
        drivers.insert(0, "wind + heavy load")
    return Assessment(level=level, drivers=tuple(drivers))


# --- Aggregation -----------------------------------------------------------------


def attribute_miles(markers: Sequence[float], total_miles: float) -> list[float]:
    """Each checkpoint 'owns' the stretch halfway to its neighbours (first/last own to the ends)."""
    edges = [0.0] + [(a + b) / 2 for a, b in zip(markers, markers[1:])] + [total_miles]
    return [edges[i + 1] - edges[i] for i in range(len(markers))]


@dataclass(frozen=True)
class RiskSummary:
    miles_by_level: dict[Risk, float]
    avg_risk: float  # mile-weighted mean of the 0-4 level, 0 = all Low
    max_level: Risk

    @property
    def blocked(self) -> bool:
        return self.max_level == Risk.NO_TRAVEL


def summarize(levels: Sequence[Risk], owned_miles: Sequence[float]) -> RiskSummary:
    miles = {risk: 0.0 for risk in Risk}
    for level, m in zip(levels, owned_miles):
        miles[level] += m
    total = sum(owned_miles)
    avg = sum(int(level) * m for level, m in zip(levels, owned_miles)) / total if total else 0.0
    return RiskSummary(miles_by_level=miles, avg_risk=avg, max_level=max(levels, default=Risk.LOW))


# --- Ranking ----------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    name: str
    summary: RiskSummary
    duration_min: float


def _fmt_miles(v: float) -> str:
    return f"{v:.0f} mi"


def _fmt_duration(minutes: float) -> str:
    h, m = divmod(int(round(minutes)), 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def _criteria(c: Candidate, tol: float) -> list[tuple[str, float, float, Callable[[float], str]]]:
    """(label, bucketed value used for comparison, raw value, formatter), in priority order.

    Routes containing No Travel stretches are infeasible, so they sort after everything else;
    then the brief's order: Severe miles, High miles, average risk, travel time.
    """
    m = c.summary.miles_by_level
    return [
        ("No Travel miles", round(m[Risk.NO_TRAVEL] / tol), m[Risk.NO_TRAVEL], _fmt_miles),
        ("Severe miles", round(m[Risk.SEVERE] / tol), m[Risk.SEVERE], _fmt_miles),
        ("High miles", round(m[Risk.HIGH] / tol), m[Risk.HIGH], _fmt_miles),
        ("average risk", round(c.summary.avg_risk, 2), c.summary.avg_risk, lambda v: f"{v:.2f}"),
        ("travel time", round(c.duration_min), c.duration_min, _fmt_duration),
    ]


def rank_key(candidate: Candidate, tolerance_miles: float = 1.0) -> tuple:
    return tuple(bucket for _, bucket, _, _ in _criteria(candidate, tolerance_miles))


def explain_choice(best: Candidate, runner_up: Candidate | None, tolerance_miles: float = 1.0) -> str | None:
    """One sentence naming the first criterion on which `best` beat `runner_up`."""
    if runner_up is None:
        return None
    for (label, bucket_a, raw_a, fmt), (_, bucket_b, raw_b, _) in zip(
        _criteria(best, tolerance_miles), _criteria(runner_up, tolerance_miles)
    ):
        if bucket_a == bucket_b:
            continue
        if label == "travel time":
            return (
                f"{best.name} and {runner_up.name} carry the same weather risk; "
                f"{best.name} is faster ({fmt(raw_a)} vs {fmt(raw_b)})."
            )
        comparative = "lower" if label == "average risk" else "fewer"
        return f"{best.name} has {comparative} {label} than {runner_up.name} ({fmt(raw_a)} vs {fmt(raw_b)})."
    return f"{best.name} and {runner_up.name} are equivalent on every criterion."
