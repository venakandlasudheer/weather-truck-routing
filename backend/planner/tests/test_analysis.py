from datetime import timedelta
from unittest.mock import patch

from django.test import SimpleTestCase

from planner.services import analysis, corridor, heatmap
from planner.services.mapbox import Place

from .helpers import DEPARTURE, make_path, midnight, series

ORIGIN = Place(35.0, -100.0, "West")
DEST = Place(35.0, -90.0, "East")

DIRECT = [(-100, 35), (-90, 35)]  # ~567 mi along lat 35
NORTHERN = [(-100, 35), (-95, 37.5), (-90, 35)]  # longer, passes well north of the storm


def storm_over_direct_route(load_lb=20_000):
    """Wind of 40 mph in a box around the direct route; calm elsewhere."""

    def fake_fetch(points, start, end):
        out = []
        for lat, lon in points:
            stormy = 34 <= lat <= 36 and -97 <= lon <= -93
            out.append(series(midnight(start), wind=lambda t, s=stormy: 40.0 if s else 8.0))
        return out

    return fake_fetch


def run(paths, fake_fetch, load=20_000, interval=25, departure=DEPARTURE):
    with patch.object(analysis, "find_routes", return_value=paths), patch.object(
        analysis, "fetch_hourly", side_effect=fake_fetch
    ):
        return analysis.analyze(ORIGIN, DEST, departure, load, interval)


class AnalysisTests(SimpleTestCase):
    def setUp(self):
        self.paths = [make_path(DIRECT), make_path(NORTHERN)]

    def test_recommends_the_longer_route_that_avoids_the_storm(self):
        result = run(self.paths, storm_over_direct_route())
        best = result["routes"][0]
        self.assertEqual(best["id"], "r2")
        self.assertTrue(best["recommended"])
        direct = next(r for r in result["routes"] if r["id"] == "r1")
        self.assertGreater(direct["summary"]["miles_by_level"]["HIGH"], 0)
        self.assertEqual(best["summary"]["miles_by_level"]["HIGH"], 0)
        self.assertGreater(best["duration_minutes"], direct["duration_minutes"])
        self.assertTrue(direct["fastest"])
        self.assertIn("Trade-off", " ".join(result["recommendation"]["reasons"]))

    def test_heavy_load_escalates_the_same_wind_to_severe(self):
        light = run(self.paths, storm_over_direct_route(), load=20_000)
        heavy = run(self.paths, storm_over_direct_route(), load=45_000)
        pick = lambda res: next(r for r in res["routes"] if r["id"] == "r1")["summary"]["miles_by_level"]
        self.assertEqual(pick(light)["SEVERE"], 0)
        self.assertGreater(pick(heavy)["SEVERE"], 0)

    def test_weather_is_sampled_at_each_checkpoints_eta(self):
        # Wind is only dangerous 18:00-20:59 UTC. A truck driving 40 mph reaches that window mid-route.
        slow = make_path(DIRECT, mph=40)

        def time_boxed(points, start, end):
            return [
                series(midnight(start), wind=lambda t: 40.0 if 18 <= t.hour <= 20 else 5.0) for _ in points
            ]

        result = run([slow], time_boxed)
        flagged = [c for c in result["routes"][0]["checkpoints"] if c["level"] >= 2]
        clear = [c for c in result["routes"][0]["checkpoints"] if c["level"] == 0]
        self.assertTrue(flagged and clear)
        for cp in flagged:
            hour = int(cp["eta"][11:13]) + int(cp["eta"][14:16]) / 60
            self.assertTrue(17.5 <= hour < 21.5, cp)
        # ...and the same trip leaving earlier misses the window entirely
        early = run([slow], time_boxed, departure=DEPARTURE - timedelta(hours=6))
        self.assertEqual(early["routes"][0]["summary"]["max_level"], 0)

    def test_checkpoints_start_at_zero_end_at_destination_and_follow_the_interval(self):
        result = run(self.paths, storm_over_direct_route(), interval=50)
        cps = result["routes"][0]["checkpoints"]
        self.assertEqual(cps[0]["mile"], 0)
        self.assertEqual(cps[0]["eta"], "2026-12-20T08:00:00Z")
        self.assertEqual(cps[1]["mile"], 50)
        self.assertAlmostEqual(cps[-1]["mile"], result["routes"][0]["distance_miles"], delta=0.1)

    def test_segments_tile_the_route_in_risk_colours(self):
        result = run(self.paths, storm_over_direct_route())
        direct = next(r for r in result["routes"] if r["id"] == "r1")
        levels = [s["level"] for s in direct["segments"]]
        self.assertIn(0, levels)
        self.assertIn(2, levels)
        for a, b in zip(levels, levels[1:]):
            self.assertNotEqual(a, b, "adjacent equal-risk segments should be merged")
        self.assertAlmostEqual(direct["segments"][0]["coordinates"][0][0], -100, delta=0.01)
        self.assertAlmostEqual(direct["segments"][-1]["coordinates"][-1][0], -90, delta=0.01)

    def test_all_routes_blocked_is_called_out(self):
        gale = lambda points, start, end: [series(midnight(start), wind=lambda t: 60.0) for _ in points]
        result = run(self.paths, gale)
        self.assertTrue(result["recommendation"]["blocked"])
        self.assertIn("Every route", result["recommendation"]["headline"])

    def test_single_route_warns(self):
        result = run([self.paths[0]], storm_over_direct_route())
        self.assertEqual(len(result["routes"]), 1)
        self.assertTrue(any("1 distinct route" in w for w in result["meta"]["warnings"]))

    def test_forecast_past_the_window_is_flagged(self):
        short = lambda points, start, end: [series(midnight(start), hours=10) for _ in points]
        result = run([self.paths[0]], short)
        self.assertTrue(any("forecast" in w for w in result["meta"]["warnings"]))
        self.assertTrue(result["routes"][0]["checkpoints"][-1]["forecast_clamped"])

    def test_one_weather_batch_covers_all_routes(self):
        with patch.object(analysis, "find_routes", return_value=self.paths), patch.object(
            analysis, "fetch_hourly", side_effect=storm_over_direct_route()
        ) as fetch:
            analysis.analyze(ORIGIN, DEST, DEPARTURE, 20_000, 25)
        self.assertEqual(fetch.call_count, 1)


class CorridorAndHeatmapTests(SimpleTestCase):
    def test_corridor_is_bounded_and_unique(self):
        paths = [make_path(DIRECT), make_path(NORTHERN)]
        points = corridor.corridor_points(paths)
        self.assertTrue(10 < len(points) <= 220)
        self.assertEqual(len(points), len({tuple(p) for p in points}))

    def test_corridor_widens_beyond_the_road(self):
        points = corridor.corridor_points([make_path(DIRECT)])
        lats = [p[0] for p in points]
        self.assertGreater(max(lats) - min(lats), 0.2)

    def test_heatmap_has_49_hours_per_point_and_respects_load(self):
        def fake(points, start, end):
            return [series(midnight(start), wind=lambda t: 40.0) for _ in points]

        with patch.object(heatmap, "fetch_hourly", side_effect=fake):
            light = heatmap.build_heatmap([[35.0, -95.0]], DEPARTURE, 20_000)
            heavy = heatmap.build_heatmap([[35.0, -95.0]], DEPARTURE, 50_000)
        self.assertEqual(light["hours"], 49)
        self.assertEqual(len(light["points"][0]["level"]), 49)
        self.assertEqual(set(light["points"][0]["level"]), {2})  # HIGH
        self.assertEqual(set(heavy["points"][0]["level"]), {3})  # SEVERE
        self.assertEqual(light["start"], "2026-12-20T08:00:00Z")


class BackupSourceReportingTests(SimpleTestCase):
    def test_analysis_warns_when_backup_weather_is_used(self):
        from dataclasses import replace

        def backup(points, start, end):
            return [replace(series(midnight(start)), source="met.no") for _ in points]

        result = run([make_path(DIRECT)], backup)
        self.assertTrue(any("MET Norway" in w for w in result["meta"]["warnings"]))

    def test_no_warning_with_the_primary_source(self):
        result = run([make_path(DIRECT)], storm_over_direct_route())
        self.assertFalse(any("MET Norway" in w for w in result["meta"]["warnings"]))

    def test_heatmap_reports_its_source(self):
        from dataclasses import replace

        with patch.object(heatmap, "fetch_hourly", side_effect=lambda p, s, e: [replace(series(midnight(s)), source="met.no") for _ in p]):
            self.assertEqual(heatmap.build_heatmap([[35.0, -95.0]], DEPARTURE, 20_000)["source"], "met.no")
        with patch.object(heatmap, "fetch_hourly", side_effect=lambda p, s, e: [series(midnight(s)) for _ in p]):
            self.assertEqual(heatmap.build_heatmap([[35.0, -95.0]], DEPARTURE, 20_000)["source"], "open-meteo")
