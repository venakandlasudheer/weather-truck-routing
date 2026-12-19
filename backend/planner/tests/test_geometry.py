from django.test import SimpleTestCase

from planner.services.geometry import haversine_miles, sample_miles, simplify

from .helpers import make_path


class GeometryTests(SimpleTestCase):
    def test_haversine_one_degree_of_latitude(self):
        self.assertAlmostEqual(haversine_miles((0, 0), (0, 1)), 69.09, delta=0.2)

    def test_sample_miles_includes_start_and_end(self):
        self.assertEqual(sample_miles(100, 25), [0.0, 25, 50, 75, 100])
        self.assertEqual(sample_miles(60, 25), [0.0, 25, 50, 60])

    def test_sample_miles_drops_a_stop_hugging_the_destination(self):
        self.assertEqual(sample_miles(50.4, 25), [0.0, 25, 50.4])

    def test_path_totals_match_requested_distance_and_time(self):
        path = make_path([(-100, 35), (-90, 35)], mph=60)
        self.assertAlmostEqual(path.total_miles / 60 * 3600, path.total_seconds, delta=1)

    def test_eta_interpolation_halfway(self):
        path = make_path([(-100, 35), (-90, 35)], mph=60)
        mid = path.at(path.total_miles / 2)
        self.assertAlmostEqual(mid.seconds, path.total_seconds / 2, delta=5)
        self.assertAlmostEqual(mid.lon, -95, delta=0.05)

    def test_at_clamps_outside_the_route(self):
        path = make_path([(-100, 35), (-90, 35)])
        self.assertEqual(path.at(-5).seconds, 0)
        self.assertAlmostEqual(path.at(path.total_miles + 50).seconds, path.total_seconds)

    def test_segment_durations_shift_time_to_slow_stretches(self):
        from planner.services.geometry import METERS_PER_MILE, RoutePath

        coords = [(0.0, 0.0), (0.5, 0.0), (1.0, 0.0)]
        # first half takes 3x longer than the second (e.g. city driving, then highway)
        path = RoutePath.build(coords, 69.17 * METERS_PER_MILE, 4000, segment_durations=[3000, 1000])
        self.assertAlmostEqual(path.at(path.total_miles / 2).seconds, 3000, delta=5)

    def test_misaligned_segment_durations_fall_back_to_proportional(self):
        from planner.services.geometry import METERS_PER_MILE, RoutePath

        coords = [(0.0, 0.0), (0.5, 0.0), (1.0, 0.0)]
        path = RoutePath.build(coords, 69.17 * METERS_PER_MILE, 4000, segment_durations=[1, 2, 3, 4])
        self.assertAlmostEqual(path.at(path.total_miles / 2).seconds, 2000, delta=5)

    def test_slice_covers_requested_range(self):
        path = make_path([(-100, 35), (-90, 35)])
        part = path.slice(100, 200)
        self.assertAlmostEqual(part[0][0], path.at(100).lon)
        self.assertAlmostEqual(part[-1][0], path.at(200).lon)
        self.assertGreater(len(part), 2)

    def test_simplify_keeps_corners_and_drops_collinear_points(self):
        line = [(0, 0), (1, 0.00001), (2, 0), (2, 2)]
        self.assertEqual(simplify(line, 0.001), [(0, 0), (2, 0), (2, 2)])
