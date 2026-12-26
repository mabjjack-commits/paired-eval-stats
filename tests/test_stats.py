import itertools
import random
import unittest
from decimal import Decimal
from statistics import mean, quantiles

from paired_eval_stats.data import InputError, Row, Run, SCALE
from paired_eval_stats.stats import bootstrap, compare, exact_mcnemar


class ExactTests(unittest.TestCase):
    def test_enumerate_all_fair_signs(self):
        # Count outcomes at least as far from equality, independently of the recurrence.
        for n in range(13):
            distances = [abs(sum(bits)) for bits in itertools.product((-1, 1), repeat=n)]
            for gains in range(n + 1):
                observed = abs(2 * gains - n)
                extreme = sum(d >= observed for d in distances)
                expected = Decimal(extreme) / len(distances)
                self.assertEqual(exact_mcnemar(gains, n - gains), expected)

    def test_known_tails_and_boundary(self):
        for a, b, expected in [(0, 0, "1"), (1, 0, "1"), (7, 7, "1"),
                               (0, 6, "0.03125"), (9, 1, "0.021484375"),
                               (3, 1, "0.625")]:
            self.assertEqual(exact_mcnemar(a, b), Decimal(expected))
            self.assertEqual(exact_mcnemar(b, a), Decimal(expected))

    def test_underflow_never_reported_as_zero(self):
        rows = {str(i): Row(0, None) for i in range(20000)}
        other = {k: Row(SCALE, None) for k in rows}
        a, b = [Run("ok", "pass", False, d) for d in (rows, other)]
        test = compare(a, b, "binary", "error", 2000, 0, {})["mcnemar"]
        self.assertIsNone(test["p_value"])
        self.assertGreater(Decimal(test["p_decimal"]), 0)
        self.assertAlmostEqual(float(Decimal(test["p_decimal"]) * (1 << 19999)), 1)


class BootstrapTests(unittest.TestCase):
    def test_resampling_matches_explicit_row_expansion(self):
        # Same RNG sequence, reference implementation materializes every sampled row.
        groups = [[i - 5] * (i % 4 + 1) for i in range(10)]
        blocks = [(sum(group) * SCALE, len(group)) for group in groups]
        rng = random.Random(42)
        samples = []
        for _ in range(1000):
            rows = []
            for _ in groups:
                rows.extend(groups[rng.randrange(len(groups))])
            samples.append(mean(rows))
        cuts = quantiles(samples, n=40, method="inclusive")
        ci = bootstrap(blocks, 1000, 42, [])
        self.assertAlmostEqual(ci["low"], cuts[0])
        self.assertAlmostEqual(ci["high"], cuts[-1])

    def test_constant_change_collapses_interval(self):
        warnings = []
        ci = bootstrap([(2 * SCALE, 1)] * 30, 1000, 1, warnings)
        self.assertEqual((ci["low"], ci["high"]), (2, 2))
        self.assertIn("Collapsed", warnings[0])

    def test_insufficient_units(self):
        warnings = []
        self.assertIsNone(bootstrap([(0, 5)] * 9, 1000, 4, warnings))
        self.assertTrue(warnings)

    def test_draw_budget(self):
        with self.assertRaisesRegex(InputError, "draws"):
            bootstrap([(0, 1)] * 801, 50000, 4, [])
