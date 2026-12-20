from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.test import APISimpleTestCase

from planner.services import analysis, demo_weather, heatmap, weather
from planner.services.mapbox import Place
from planner.services.risk import Risk, assess

from .helpers import DEPARTURE, make_path

O, D = Place(32.7767, -96.797, "Dallas"), Place(39.7392, -104.9903, "Denver")
VIA_AMARILLO = make_path([(-96.80, 32.78), (-98.49, 33.91), (-100.4, 34.6), (-101.83, 35.22), (-103.2, 37.0), (-104.99, 39.74)], mph=62)
VIA_WICHITA = make_path([(-96.80, 32.78), (-97.52, 35.47), (-97.34, 37.69), (-100.0, 38.9), (-104.99, 39.74)], mph=64)
VIA_LUBBOCK = make_path([(-96.80, 32.78), (-101.85, 33.58), (-103.2, 35.0), (-104.5, 37.0), (-104.99, 39.74)], mph=60)
CORRIDORS = [VIA_AMARILLO, VIA_WICHITA, VIA_LUBBOCK]


def run(load, **kw):
    with patch.object(analysis, "find_routes", return_value=CORRIDORS):
        return analysis.analyze(O, D, DEPARTURE, load, 25, weather_mode="demo", **kw)


class DemoWeatherTests(SimpleTestCase):
    def test_every_risk_band_is_reachable_and_the_load_rules_matter(self):
        seen = {load: set() for load in (25_000, 45_000)}
        for lat in range(32, 41):
            for lon in range(-106, -95):
                for hour in range(0, 30, 2):
                    wind, rain, snow = demo_weather.conditions(lat, lon, hour)
                    for load in seen:
                        seen[load].add(assess(wind, rain, snow, load).level)
        self.assertEqual(seen[25_000], set(Risk))
        self.assertEqual(seen[45_000], set(Risk))

    def test_deterministic(self):
        self.assertEqual(demo_weather.conditions(35.2, -101.8, 7), demo_weather.conditions(35.2, -101.8, 7))

    def test_series_are_labelled_and_cover_the_window(self):
        out = demo_weather.fetch_demo_hourly([(35.0, -101.0)], DEPARTURE, DEPARTURE + timedelta(hours=48))
        self.assertEqual(out[0].source, "demo")
        self.assertEqual(len(out[0].wind), 49)
        self.assertEqual(out[0].start, DEPARTURE)

    def test_demo_makes_no_network_calls(self):
        with patch.object(weather.requests, "get", side_effect=AssertionError("network used")):
            result = run(42_000)
        self.assertEqual(result["meta"]["weather_mode"], "demo")
        self.assertTrue(any("Demo mode" in w for w in result["meta"]["warnings"]))

    def test_dallas_denver_demo_exercises_everything(self):
        result = run(45_000)
        levels = {c["level"] for r in result["routes"] for c in r["checkpoints"]}
        self.assertEqual(levels, {0, 1, 2, 3, 4})
        best = result["routes"][0]
        self.assertFalse(best["fastest"], "the safest demo route should cost extra time")
        self.assertFalse(best["summary"]["blocked"])
        self.assertTrue(any(r["summary"]["blocked"] for r in result["routes"][1:]))
        self.assertIn("Trade-off", " ".join(result["recommendation"]["reasons"]))

    def test_heavier_loads_make_the_same_storm_worse(self):
        def exposure(load):
            routes = {r["id"]: r["summary"]["miles_by_level"] for r in run(load)["routes"]}
            return routes["r1"]  # the Amarillo route crosses the wind cell

        light, mid, heavy = exposure(25_000), exposure(35_000), exposure(45_000)
        self.assertLess(light["NO_TRAVEL"], mid["NO_TRAVEL"])  # 30,000 lb rule: 45-54 mph becomes No Travel
        self.assertGreater(heavy["SEVERE"] + heavy["NO_TRAVEL"], light["SEVERE"] + light["NO_TRAVEL"])
        drivers = {d for r in run(45_000)["routes"] for c in r["checkpoints"] for d in c["drivers"]}
        self.assertIn("wind + heavy load", drivers)

    def test_heatmap_demo_source_and_movement(self):
        points = [[35.3, -101.8], [38.0, -98.0]]
        data = heatmap.build_heatmap(points, DEPARTURE, 42_000, "demo")
        self.assertEqual(data["source"], "demo")
        self.assertGreater(max(data["points"][0]["level"]), 0)
        self.assertNotEqual(len(set(data["points"][0]["level"])), 1, "risk should change as the slider moves")


class DemoApiTests(APISimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_api_accepts_demo_mode(self):
        body = {
            "origin": {"lat": 32.7767, "lon": -96.797, "label": "Dallas"},
            "destination": {"lat": 39.7392, "lon": -104.9903, "label": "Denver"},
            "departure": (timezone.now() + timedelta(days=1)).isoformat(),
            "load_weight_lb": 45_000,
            "weather_mode": "demo",
        }
        with patch.object(analysis, "find_routes", return_value=CORRIDORS), patch.object(
            weather.requests, "get", side_effect=AssertionError("network used")
        ):
            res = self.client.post("/api/analyze/", body, format="json")
            heat = self.client.post(
                "/api/heatmap/",
                {"points": [[35.3, -101.8]], "departure": body["departure"], "load_weight_lb": 45_000, "weather_mode": "demo"},
                format="json",
            )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["meta"]["weather_mode"], "demo")
        self.assertEqual(heat.json()["source"], "demo")

    def test_unknown_mode_is_rejected(self):
        res = self.client.post("/api/analyze/", {"weather_mode": "mock"}, format="json")
        self.assertEqual(res.status_code, 400)
