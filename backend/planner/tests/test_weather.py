from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase

from planner.errors import UpstreamError
from planner.services import weather


def block(start="2026-12-20T00:00", hours=4, wind=10.0, rain=0.1, showers=0.05, snow=0.2):
    t0 = datetime.strptime(start, "%Y-%m-%dT%H:%M")
    return {
        "hourly": {
            "time": [(t0 + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(hours)],
            "wind_speed_10m": [wind] * hours,
            "wind_gusts_10m": [wind * 1.5] * hours,
            "rain": [rain] * hours,
            "showers": [showers] * hours,
            "snowfall": [snow] * hours,
            "temperature_2m": [30.0] * hours,
        }
    }


def ok(payload):
    r = MagicMock(status_code=200)
    r.json.return_value = payload
    return r


START = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)


class WeatherTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        patcher = patch.object(weather, "datetime", wraps=datetime)
        self.addCleanup(patcher.stop)
        mocked = patcher.start()
        mocked.now.return_value = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)

    def test_rain_includes_showers_and_units_are_requested(self):
        with patch.object(weather.requests, "get", return_value=ok(block())) as get:
            series = weather.fetch_hourly([(35.0, -95.0)], START, START + timedelta(hours=3))
        self.assertAlmostEqual(series[0].rain[0], 0.15)
        params = get.call_args.kwargs["params"]
        self.assertEqual(params["wind_speed_unit"], "mph")
        self.assertEqual(params["precipitation_unit"], "inch")
        self.assertEqual(params["timezone"], "UTC")

    def test_single_location_object_and_multi_location_list_both_parse(self):
        with patch.object(weather.requests, "get", return_value=ok([block(wind=5), block(wind=9)])):
            two = weather.fetch_hourly([(35.0, -95.0), (36.0, -96.0)], START, START)
        self.assertEqual([s.wind[0] for s in two], [5.0, 9.0])

    def test_points_are_batched_deduplicated_and_cached(self):
        points = [(30 + i * 0.01 * 3, -95.0) for i in range(120)]  # 120 distinct 0.03-degree-spaced points

        def fake_get(url, params, timeout, headers=None):
            n = len(params["latitude"].split(","))
            return ok([block() for _ in range(n)])

        with patch.object(weather.requests, "get", side_effect=fake_get) as get:
            weather.fetch_hourly(points + points[:10], START, START)
            self.assertEqual(get.call_count, 3)  # 120 unique / 50 per request
            weather.fetch_hourly(points, START, START)
            self.assertEqual(get.call_count, 3)  # second call served from cache

    def test_sample_uses_nearest_hour_and_flags_clamping(self):
        with patch.object(weather.requests, "get", return_value=ok(block(hours=4))):
            s = weather.fetch_hourly([(35.0, -95.0)], START, START)[0]
        self.assertFalse(s.sample(s.start + timedelta(hours=1, minutes=20)).clamped)
        self.assertTrue(s.sample(s.start + timedelta(hours=9)).clamped)
        self.assertTrue(s.sample(s.start - timedelta(hours=2)).clamped)

    def test_error_responses_become_upstream_errors(self):
        bad = MagicMock(status_code=400)
        bad.json.return_value = {"error": True, "reason": "Parameter 'start_date' is out of range"}
        with patch.object(weather.requests, "get", return_value=bad):
            with self.assertRaisesRegex(UpstreamError, "out of range"):
                weather.fetch_hourly([(35.0, -95.0)], START, START)

    def test_forecast_window_is_clamped_to_the_horizon(self):
        far = datetime(2027, 3, 1, tzinfo=timezone.utc)
        with patch.object(weather.requests, "get", return_value=ok(block())) as get:
            weather.fetch_hourly([(35.0, -95.0)], START, far)
        self.assertEqual(get.call_args.kwargs["params"]["end_date"], "2027-01-02")


def limited(reason, status=429):
    r = MagicMock(status_code=status)
    r.json.return_value = {"error": True, "reason": reason}
    return r


class RateLimitTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        for target in (patch.object(weather.time, "sleep"), patch.object(weather, "datetime", wraps=datetime)):
            mocked = target.start()
            self.addCleanup(target.stop)
        mocked.now.return_value = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)

    def test_transient_429_is_retried_then_succeeds(self):
        responses = [limited("Too many concurrent requests"), ok(block())]
        with patch.object(weather.requests, "get", side_effect=responses) as get:
            weather.fetch_hourly([(35.0, -95.0)], START, START)
        self.assertEqual(get.call_count, 2)

    def test_429_message_includes_the_services_reason(self):
        with patch.object(weather.requests, "get", return_value=limited("Minutely API request limit exceeded.")) as get:
            with self.assertRaisesRegex(UpstreamError, "Minutely API request limit exceeded"):
                weather.fetch_hourly([(35.0, -95.0)], START, START)
        self.assertEqual(get.call_count, weather.ATTEMPTS)

    def test_hourly_or_daily_limits_are_not_retried(self):
        with patch.object(weather.requests, "get", return_value=limited("Hourly API request limit exceeded.")) as get:
            with self.assertRaisesRegex(UpstreamError, "Hourly"):
                weather.fetch_hourly([(35.0, -95.0)], START, START)
        self.assertEqual(get.call_count, 1)

    def test_server_errors_report_the_status(self):
        with patch.object(weather.requests, "get", return_value=limited("boom", status=503)):
            with self.assertRaisesRegex(UpstreamError, "HTTP 503"):
                weather.fetch_hourly([(35.0, -95.0)], START, START)

    def test_probe_reports_success_and_failure(self):
        with patch.object(weather.requests, "get", return_value=ok(block())):
            self.assertTrue(weather.probe()["ok"])
        with patch.object(weather.requests, "get", return_value=limited("Daily API request limit exceeded.")):
            result = weather.probe()
        self.assertFalse(result["ok"])
        self.assertIn("Daily", result["message"])
