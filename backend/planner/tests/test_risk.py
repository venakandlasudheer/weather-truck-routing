from django.test import SimpleTestCase

from planner.services.risk import (
    Candidate,
    Risk,
    assess,
    attribute_miles,
    explain_choice,
    rank_key,
    summarize,
)

LIGHT = 10_000


def level(wind=0.0, rain=0.0, snow=0.0, load=LIGHT) -> Risk:
    return assess(wind, rain, snow, load).level


class ThresholdTests(SimpleTestCase):
    def test_wind_bands(self):
        cases = [(0, Risk.LOW), (24.9, Risk.LOW), (25, Risk.MODERATE), (34.9, Risk.MODERATE),
                 (35, Risk.HIGH), (44.9, Risk.HIGH), (45, Risk.SEVERE), (54.9, Risk.SEVERE),
                 (55, Risk.NO_TRAVEL), (80, Risk.NO_TRAVEL)]
        for wind, expected in cases:
            with self.subTest(wind=wind):
                self.assertEqual(level(wind=wind, load=0), expected)

    def test_rain_bands(self):
        cases = [(0.09, Risk.LOW), (0.10, Risk.MODERATE), (0.24, Risk.MODERATE), (0.25, Risk.HIGH),
                 (0.49, Risk.HIGH), (0.50, Risk.SEVERE), (1.00, Risk.SEVERE), (1.01, Risk.NO_TRAVEL)]
        for rain, expected in cases:
            with self.subTest(rain=rain):
                self.assertEqual(level(rain=rain), expected)

    def test_snow_bands(self):
        cases = [(0.4, Risk.LOW), (0.5, Risk.MODERATE), (0.99, Risk.MODERATE), (1.0, Risk.HIGH),
                 (1.99, Risk.HIGH), (2.0, Risk.SEVERE), (3.0, Risk.SEVERE), (3.01, Risk.NO_TRAVEL)]
        for snow, expected in cases:
            with self.subTest(snow=snow):
                self.assertEqual(level(snow=snow), expected)

    def test_overall_is_worst_factor(self):
        self.assertEqual(level(wind=26, rain=0.3, snow=0.6), Risk.HIGH)

    def test_drivers_name_the_worst_factors(self):
        self.assertEqual(assess(10, 0.3, 0.6, LIGHT).drivers, ("rain",))
        self.assertEqual(assess(10, 0, 0, LIGHT).drivers, ())


class LoadRuleTests(SimpleTestCase):
    def test_55_mph_is_no_travel_for_any_load(self):
        self.assertEqual(level(wind=55, load=0), Risk.NO_TRAVEL)
        self.assertEqual(level(wind=55, load=LIGHT), Risk.NO_TRAVEL)

    def test_45_to_54_mph_over_30k_is_no_travel(self):
        self.assertEqual(level(wind=45, load=30_001), Risk.NO_TRAVEL)
        self.assertEqual(level(wind=54.9, load=80_000), Risk.NO_TRAVEL)

    def test_45_to_54_mph_at_or_under_30k_stays_severe(self):
        self.assertEqual(level(wind=50, load=30_000), Risk.SEVERE)
        self.assertEqual(level(wind=50, load=10_000), Risk.SEVERE)

    def test_35_to_44_mph_over_40k_is_severe(self):
        self.assertEqual(level(wind=35, load=40_001), Risk.SEVERE)
        self.assertEqual(level(wind=44.9, load=60_000), Risk.SEVERE)

    def test_35_to_44_mph_at_or_under_40k_stays_high(self):
        self.assertEqual(level(wind=40, load=40_000), Risk.HIGH)
        self.assertEqual(level(wind=40, load=20_000), Risk.HIGH)

    def test_load_rules_only_apply_to_wind(self):
        self.assertEqual(level(rain=0.3, load=80_000), Risk.HIGH)

    def test_load_rule_is_reported_as_a_driver(self):
        self.assertEqual(assess(40, 0, 0, 50_000).drivers, ("wind + heavy load",))
        self.assertEqual(assess(40, 0, 0, 20_000).drivers, ("wind",))

    def test_load_never_lowers_risk(self):
        self.assertEqual(level(wind=40, rain=0.6, load=50_000), Risk.SEVERE)


class AggregationTests(SimpleTestCase):
    def test_attribute_miles_covers_the_whole_route(self):
        owned = attribute_miles([0, 25, 50, 60], 60)
        self.assertAlmostEqual(sum(owned), 60)
        self.assertEqual(owned, [12.5, 25.0, 17.5, 5.0])

    def test_summarize_miles_and_average(self):
        s = summarize([Risk.LOW, Risk.HIGH, Risk.SEVERE], [10, 20, 10])
        self.assertEqual(s.miles_by_level[Risk.HIGH], 20)
        self.assertAlmostEqual(s.avg_risk, (0 * 10 + 2 * 20 + 3 * 10) / 40)
        self.assertEqual(s.max_level, Risk.SEVERE)
        self.assertFalse(s.blocked)
        self.assertTrue(summarize([Risk.NO_TRAVEL], [5]).blocked)


def cand(name, levels_miles, minutes):
    levels = [lv for lv, _ in levels_miles]
    miles = [m for _, m in levels_miles]
    return Candidate(name, summarize(levels, miles), minutes)


class RankingTests(SimpleTestCase):
    def pick(self, *cands):
        return min(cands, key=rank_key)

    def test_fewest_severe_miles_wins_over_everything(self):
        fast_but_severe = cand("A", [(Risk.SEVERE, 30), (Risk.LOW, 470)], 300)
        slow_but_clear = cand("B", [(Risk.HIGH, 200), (Risk.LOW, 300)], 600)
        self.assertEqual(self.pick(fast_but_severe, slow_but_clear).name, "B")

    def test_high_miles_break_a_severe_tie(self):
        a = cand("A", [(Risk.HIGH, 80), (Risk.LOW, 420)], 400)
        b = cand("B", [(Risk.HIGH, 40), (Risk.LOW, 460)], 500)
        self.assertEqual(self.pick(a, b).name, "B")

    def test_average_risk_breaks_a_severe_and_high_tie(self):
        a = cand("A", [(Risk.MODERATE, 200), (Risk.LOW, 300)], 400)
        b = cand("B", [(Risk.MODERATE, 50), (Risk.LOW, 450)], 500)
        self.assertEqual(self.pick(a, b).name, "B")

    def test_time_is_last_resort(self):
        a = cand("A", [(Risk.LOW, 500)], 480)
        b = cand("B", [(Risk.LOW, 520)], 420)
        self.assertEqual(self.pick(a, b).name, "B")

    def test_no_travel_route_is_ranked_last_even_if_otherwise_clean(self):
        blocked = cand("A", [(Risk.NO_TRAVEL, 20), (Risk.LOW, 480)], 300)
        severe = cand("B", [(Risk.SEVERE, 100), (Risk.LOW, 400)], 500)
        self.assertEqual(self.pick(blocked, severe).name, "B")

    def test_sub_mile_differences_are_ties(self):
        a = cand("A", [(Risk.HIGH, 20.2), (Risk.LOW, 480)], 500)
        b = cand("B", [(Risk.HIGH, 20.4), (Risk.LOW, 480)], 450)
        self.assertEqual(self.pick(a, b).name, "B")  # tie on High miles -> faster wins

    def test_explanation_names_the_deciding_criterion(self):
        a = cand("Route A", [(Risk.SEVERE, 30), (Risk.LOW, 470)], 300)
        b = cand("Route B", [(Risk.LOW, 500)], 600)
        self.assertIn("fewer Severe miles", explain_choice(b, a))
        self.assertIsNone(explain_choice(b, None))
