from unittest.mock import patch

from django.test import SimpleTestCase

from planner.errors import NoRouteError
from planner.services import mapbox, route_finder
from planner.services.geometry import METERS_PER_MILE, haversine_miles
from planner.services.mapbox import Place, RawRoute

from .helpers import densify

ORIGIN = Place(35.0, -100.0, "West")
DEST = Place(35.0, -90.0, "East")


def raw(waypoints, mph=60.0):
    coords = densify(waypoints)
    miles = sum(haversine_miles(a, b) for a, b in zip(coords, coords[1:]))
    return RawRoute(coords, miles * METERS_PER_MILE, miles / mph * 3600, None)


DIRECT = raw([(-100, 35), (-90, 35)])
NORTH = raw([(-100, 35), (-95, 37.5), (-90, 35)])
SOUTH = raw([(-100, 35), (-95, 32.5), (-90, 35)])
NEAR_DUPLICATE = raw([(-100, 35), (-95, 35.01), (-90, 35)])  # hugs the direct route
SILLY_DETOUR = raw([(-100, 35), (-95, 44), (-90, 35)], mph=60)


class RouteFinderTests(SimpleTestCase):
    def test_uses_mapbox_alternatives_when_there_are_three(self):
        with patch.object(route_finder, "fetch_directions", return_value=[DIRECT, NORTH, SOUTH]) as fetch:
            paths = route_finder.find_routes(ORIGIN, DEST)
        self.assertEqual(len(paths), 3)
        self.assertEqual(fetch.call_count, 1)

    def test_drops_near_duplicate_alternatives(self):
        with patch.object(route_finder, "fetch_directions", return_value=[DIRECT, NEAR_DUPLICATE, NORTH]), patch.object(
            route_finder, "_detour_waypoints", return_value=[]
        ):
            paths = route_finder.find_routes(ORIGIN, DEST)
        self.assertEqual(len(paths), 2)

    def test_forces_variety_with_detour_waypoints_when_mapbox_returns_one_route(self):
        calls = []

        def fake(origin, dest, via=None, alternatives=True):
            calls.append(via)
            if via is None:
                return [DIRECT]
            return [NORTH] if via[1] > 35 else [SOUTH]

        with patch.object(route_finder, "fetch_directions", side_effect=fake):
            paths = route_finder.find_routes(ORIGIN, DEST)
        self.assertEqual(len(paths), 3)
        self.assertIsNone(calls[0])
        self.assertTrue(all(v is not None for v in calls[1:]))

    def test_rejects_absurdly_slow_detours(self):
        def fake(origin, dest, via=None, alternatives=True):
            return [DIRECT] if via is None else [SILLY_DETOUR]

        with patch.object(route_finder, "fetch_directions", side_effect=fake):
            paths = route_finder.find_routes(ORIGIN, DEST)
        self.assertEqual(len(paths), 1)

    def test_detour_failures_are_tolerated(self):
        def fake(origin, dest, via=None, alternatives=True):
            if via is None:
                return [DIRECT]
            raise NoRouteError("nope")

        with patch.object(route_finder, "fetch_directions", side_effect=fake):
            self.assertEqual(len(route_finder.find_routes(ORIGIN, DEST)), 1)

    def test_attempts_are_capped_to_protect_the_mapbox_quota(self):
        calls = []

        def fake(origin, dest, via=None, alternatives=True):
            calls.append(via)
            return [DIRECT]

        with patch.object(route_finder, "fetch_directions", side_effect=fake):
            route_finder.find_routes(ORIGIN, DEST)
        self.assertLessEqual(len(calls), 1 + route_finder.MAX_DETOUR_ATTEMPTS)

    def test_applies_the_truck_duration_factor(self):
        with self.settings(TRUCK_DURATION_FACTOR=1.25):
            path = route_finder.to_path(DIRECT)
        self.assertAlmostEqual(path.total_seconds, DIRECT.duration_s * 1.25, delta=1)


class MapboxParsingTests(SimpleTestCase):
    def route_json(self, durations):
        return {
            "distance": 1000.0,
            "duration": 100.0,
            "geometry": {"coordinates": [[0, 0], [0.1, 0], [0.2, 0]]},
            "legs": [{"annotation": {"duration": durations}}],
        }

    def test_keeps_aligned_segment_durations(self):
        self.assertEqual(mapbox._parse_route(self.route_json([40, 60])).segment_durations, [40.0, 60.0])

    def test_drops_misaligned_segment_durations(self):
        self.assertIsNone(mapbox._parse_route(self.route_json([40, 30, 30])).segment_durations)

    def test_missing_token_is_a_config_error(self):
        from planner.errors import ConfigError

        with self.settings(MAPBOX_TOKEN=""):
            with self.assertRaises(ConfigError):
                mapbox.geocode("dallas")
