from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APISimpleTestCase

from planner.errors import NoRouteError, UpstreamError
from planner.services import analysis, heatmap, mapbox
from planner.services.mapbox import Place

from .helpers import make_path, midnight, series


def payload(**overrides):
    body = {
        "origin": {"lat": 35.0, "lon": -100.0, "label": "West"},
        "destination": {"lat": 35.0, "lon": -90.0, "label": "East"},
        "departure": (timezone.now() + timedelta(days=1)).isoformat(),
        "load_weight_lb": 42_000,
        "interval_miles": 25,
    }
    body.update(overrides)
    return body


def calm(points, start, end):
    return [series(midnight(start)) for _ in points]


class ApiTests(APISimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_health(self):
        self.assertEqual(self.client.get("/api/health/").json(), {"status": "ok"})

    def test_weather_diagnostics_endpoint(self):
        with patch("planner.services.weather.probe", return_value={"ok": False, "message": "limited", "elapsed_ms": 5}):
            body = self.client.get("/api/health/weather/").json()
        self.assertEqual(body, {"ok": False, "message": "limited", "elapsed_ms": 5})

    def test_analyze_happy_path_shape(self):
        paths = [make_path([(-100, 35), (-90, 35)]), make_path([(-100, 35), (-95, 37.5), (-90, 35)])]
        with patch.object(analysis, "find_routes", return_value=paths), patch.object(analysis, "fetch_hourly", side_effect=calm):
            res = self.client.post("/api/analyze/", payload(), format="json")
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(len(body["routes"]), 2)
        self.assertEqual(body["routes"][0]["rank"], 1)
        self.assertEqual(body["recommendation"]["route_id"], body["routes"][0]["id"])
        self.assertTrue(body["corridor"])
        cp = body["routes"][0]["checkpoints"][0]
        for key in ("mile", "eta", "level", "level_name", "wind_mph", "rain_in_hr", "snow_in_hr", "drivers"):
            self.assertIn(key, cp)

    def test_validation_errors_use_the_error_envelope(self):
        cases = {
            "load_weight_lb": payload(load_weight_lb=0),
            "departure": payload(departure=(timezone.now() - timedelta(days=2)).isoformat()),
            "interval_miles": payload(interval_miles=30),
            "destination": payload(destination={"lat": 35.0, "lon": -100.0, "label": "same"}),
        }
        for field, body in cases.items():
            with self.subTest(field=field):
                res = self.client.post("/api/analyze/", body, format="json")
                self.assertEqual(res.status_code, 400)
                error = res.json()["error"]
                self.assertEqual(error["code"], "validation_error")
                self.assertIn(field, error["fields"])

    def test_departure_too_far_ahead_is_rejected(self):
        res = self.client.post("/api/analyze/", payload(departure=(timezone.now() + timedelta(days=30)).isoformat()), format="json")
        self.assertEqual(res.status_code, 400)

    def test_upstream_and_routing_failures_map_to_http_statuses(self):
        for exc, status in ((UpstreamError("down"), 502), (NoRouteError("no road"), 422)):
            with self.subTest(exc=type(exc).__name__), patch.object(analysis, "find_routes", side_effect=exc):
                res = self.client.post("/api/analyze/", payload(), format="json")
                self.assertEqual(res.status_code, status)
                self.assertEqual(res.json()["error"]["message"], str(exc))

    @override_settings(MAPBOX_TOKEN="")
    def test_missing_token_is_reported_not_crashed(self):
        res = self.client.post("/api/analyze/", payload(), format="json")
        self.assertEqual(res.status_code, 503)
        self.assertEqual(res.json()["error"]["code"], "not_configured")

    def test_geocode(self):
        with patch.object(mapbox, "geocode", return_value=[Place(32.78, -96.8, "Dallas, Texas")]):
            res = self.client.get("/api/geocode/", {"q": "dall"})
        self.assertEqual(res.json()["results"], [{"label": "Dallas, Texas", "lat": 32.78, "lon": -96.8}])
        self.assertEqual(self.client.get("/api/geocode/", {"q": "d"}).status_code, 400)

    def test_heatmap(self):
        body = {
            "points": [[35.0, -95.0], [36.0, -96.0]],
            "departure": (timezone.now() + timedelta(days=1)).isoformat(),
            "load_weight_lb": 40_000,
        }
        with patch.object(heatmap, "fetch_hourly", side_effect=calm):
            res = self.client.post("/api/heatmap/", body, format="json")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["hours"], 49)
        self.assertEqual(len(data["points"]), 2)
        self.assertEqual(len(data["points"][0]["level"]), 49)

    def test_heatmap_rejects_oversized_or_invalid_input(self):
        base = {"departure": (timezone.now() + timedelta(days=1)).isoformat(), "load_weight_lb": 40_000}
        self.assertEqual(self.client.post("/api/heatmap/", {**base, "points": [[95, 0]]}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/heatmap/", {**base, "points": [[1, 1]] * 401}, format="json").status_code, 400)
