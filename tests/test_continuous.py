"""Cross-check nonnegative measurements and command behavior on synthetic inputs."""

import itertools
import json
import random
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from statistics import quantiles

from paired_eval_stats.continuous import _decimal100, _rank100, _signs
from paired_eval_stats.data import SCALE

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


class ReferenceTests(unittest.TestCase):
    def test_exact_sign_distribution_including_ties(self):
        for size in range(1, 12):
            distances = [abs(sum(s)) for s in itertools.product((-1, 1), repeat=size)]
            for wins in range(size + 1):
                target = abs(2 * wins - size)
                expected = sum(d >= target for d in distances) / 2**size
                result = _signs({"improved": wins, "worsened": size - wins, "tied": 7},
                                "group", [])
                self.assertEqual(result["non_ties"], size)
                self.assertEqual(result["p_value"], expected)

    def test_extreme_sign_tail_retains_decimal_string(self):
        result = _signs({"improved": 20000, "worsened": 0, "tied": 0}, "pair", [])
        self.assertIsNone(result["p_value"])
        self.assertAlmostEqual(float(Decimal(result["p_decimal"]) * 2**19999), 1)

    def test_exact_interpolation_versus_rational_reference(self):
        rng = random.Random(543)
        for n in range(2, 51):
            data = sorted(rng.randrange(0, 10**18 + 1) for _ in range(n))
            reference = quantiles([Fraction(x, SCALE) for x in data], n=100, method="inclusive")
            for percentile in [50, 95, 99]:
                text = _decimal100(_rank100(data, percentile))
                self.assertEqual(Fraction(text), reference[percentile - 1])


class MeasurementCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name) / "a.csv"
        self.trial = Path(temp.name) / "b.csv"
        self.write([1, 2], [2, 1])

    def write(self, left, right, groups=None):
        for path, values in [(self.base, left), (self.trial, right)]:
            header = "id,metric,unit,value" + (",group" if groups is not None else "")
            rows = [f"q{i},time,ms,{x}" + (f",{groups[i]}" if groups is not None else "")
                    for i, x in enumerate(values)]
            path.write_text("\n".join([header] + rows) + "\n", encoding="utf-8")

    def run_cli(self, *opts, code=0, direction="lower", kind="continuous", fmt="json"):
        args = [sys.executable, "-B", "-m", "paired_eval_stats", str(self.base),
                str(self.trial), "--kind", kind, "--format", fmt]
        if direction:
            args.extend(["--direction", direction])
        out = subprocess.run([*args, *opts], cwd=ROOT, text=True, capture_output=True, timeout=15)
        self.assertEqual(out.returncode, code, out.stderr + out.stdout)
        self.assertNotIn("Traceback", out.stderr)
        if code == 2:
            self.assertTrue(out.stderr)
            self.assertFalse(out.stdout)
            return out.stderr
        self.assertFalse(out.stderr)
        return json.loads(out.stdout) if fmt == "json" else out.stdout

    def test_hand_worked_tail_example(self):
        self.base = EXAMPLES / "tail-base.csv"
        self.trial = EXAMPLES / "tail-trial.jsonl"
        r = self.run_cli()
        self.assertEqual(r["delta"], 43 / 6)
        self.assertEqual(r["median_delta"], -1)
        self.assertEqual(r["relative_mean_change"], 43 / 125)
        self.assertEqual(r["zero_baselines"], 1)
        self.assertEqual(r["quantiles"]["baseline"], {"p50": "15", "p95": "47.5", "p99": "49.5"})
        self.assertEqual(r["quantiles"]["candidate"], {"p50": "15", "p95": "82.5", "p99": "96.5"})
        self.assertEqual(r["changes"], {"improved": 3, "worsened": 2, "tied": 1})
        self.assertIsNone(r["sign_test"])
        self.assertIsNone(r["bootstrap"])
        self.assertIsNone(r["independent_units"])
        self.assertIn("non-inferiority", r["scope"])
        self.run_cli("--max-p95", "82.5")
        self.run_cli("--max-p95", "82.499999999", code=1)

    def test_direction_and_reversing_runs(self):
        self.write([0, 2, 1], [1, 4, 1])
        lower = self.run_cli("--independent", "pair")
        higher = self.run_cli("--independent", "pair", direction="higher")
        self.assertEqual(lower["changes"]["worsened"], 2)
        self.assertEqual(higher["changes"]["improved"], 2)
        self.assertEqual(lower["delta"], higher["delta"])
        self.base, self.trial = self.trial, self.base
        reverse = self.run_cli("--independent", "pair")
        self.assertEqual(reverse["delta"], -lower["delta"])
        self.assertEqual(reverse["median_delta"], -lower["median_delta"])
        self.assertEqual(reverse["sign_test"], higher["sign_test"])

    def test_zero_baseline_and_one_item(self):
        self.write([0], [7])
        r = self.run_cli("--independent", "pair", "--repeats", "1000")
        self.assertIsNone(r["relative_mean_change"])
        self.assertEqual(r["quantiles"]["candidate"]["p95"], "7")
        self.assertEqual(r["sign_test"]["p_value"], 1)
        self.assertIsNone(r["bootstrap"])
        self.assertTrue(any("withheld" in w for w in r["warnings"]))

    def test_all_tied_never_claims_equivalence(self):
        self.write([0] * 12, [0] * 12)
        args = ["--independent", "pair", "--repeats", "1000"]
        r = self.run_cli(*args)
        self.assertEqual(r["sign_test"]["status"], "no_non_ties")
        self.assertIsNone(r["sign_test"]["p_value"])
        self.assertIsNone(r["bootstrap"])
        self.assertIn("Degenerate bootstrap interval withheld.", r["warnings"])
        self.assertNotIn("same float", " ".join(r["warnings"]))
        self.assertIn("undefined", self.run_cli(*args, fmt="markdown"))

    def test_group_signs_and_zero_sum_tie(self):
        self.write([10] * 8, [9, 9, 9, 9, 9, 20, 9, 11], ["A"] * 5 + ["B", "C", "C"])
        r = self.run_cli("--independent", "group", "--repeats", "1000")
        self.assertEqual(r["delta"], 5/8)
        self.assertEqual(r["changes"]["improved"], 6)
        self.assertEqual(r["sign_test"]["improved"], 1)
        self.assertEqual(r["sign_test"]["worsened"], 1)
        self.assertEqual(r["sign_test"]["tied"], 1)
        self.assertEqual(r["sign_test"]["p_value"], 1)
        self.assertIsNone(r["bootstrap"])
        self.assertTrue(any("25%" in w for w in r["warnings"]))
        self.assertTrue(any("withheld" in w for w in r["warnings"]))
        self.run_cli("--independent", "pair", code=2)

    def test_bootstrap_reorders_groups_deterministically(self):
        self.write([20] * 24, list(range(24)), [f"g{i // 2}" for i in range(24)])
        args = ["--seed", "42", "--repeats", "1000", "--independent", "group"]
        report = self.run_cli(*args)
        lines = self.trial.read_text().splitlines()
        self.trial.write_text("\n".join(lines[:1] + lines[:0:-1]))
        self.assertEqual(report, self.run_cli(*args))
        self.assertEqual(report["independent_units"], 12)
        self.assertEqual(report["bootstrap"]["seed"], 42)
        self.assertIsNone(self.run_cli("--independent", "group")["bootstrap"])
        self.assertIsNone(self.run_cli()["sign_test"])

    def test_p95_and_mean_gates_near_float_resolution(self):
        self.write(["999999999.999999999"] * 2, ["999999999.999999999", "1000000000"])
        r = self.run_cli("--max-p95", "999999999.999999999", "--max-regression", "0", code=1)
        self.assertEqual(r["delta"], 5e-10)
        self.assertEqual(r["median_delta"], 5e-10)
        self.assertEqual(r["quantiles"]["candidate"]["p95"], "999999999.99999999995")
        self.assertEqual([g["passed"] for g in r["gates"]], [False, False])
        self.run_cli("--max-p95", "1000000000", "--max-regression", "0.000000001")
        self.run_cli("--max-regression", "0", direction="higher")

    def test_invalid_measurements_and_mixed_units(self):
        for value in ["-0.000000001", "NaN", "Infinity", "1e99", "1000000001", "0.0000000001"]:
            self.write([1, value], [1])
            self.run_cli("--missing", "drop", code=2)
        self.write([1], [1])
        self.trial.write_text(self.trial.read_text().replace("ms", "seconds"))
        self.assertIn("unit", self.run_cli(code=2))

    def test_drop_and_strict_gate_behavior(self):
        self.write([5, 10, 50], [6, 11])
        self.run_cli(code=2)
        r = self.run_cli("--missing", "drop")
        self.assertEqual(r["delta"], 1)
        self.assertEqual(r["coverage"]["baseline_only"], 1)
        self.run_cli("--missing", "drop", "--max-p95", "0", code=2)
        self.run_cli("--missing", "drop", "--max-regression", "1", code=2)

    def test_repeated_options(self):
        for flag, first, second in [
            ("--max-p95", "0", "100"), ("--max-regression", "0", "100"),
            ("--independent", "pair", "group"), ("--missing", "error", "drop"),
            ("--seed", "0", "2"), ("--repeats", "1000", "2000"),
        ]:
            msg = self.run_cli(flag, first, f"{flag}={second}", code=2)
            self.assertIn("only once", msg)
        for flag in ["--direction=lower", "--kind=score", "--format=json"]:
            self.assertIn("only once", self.run_cli(flag, code=2))

    def test_incompatible_or_ambiguous_options(self):
        self.run_cli(direction=None, code=2)
        for opts in [
            ["--independent", "group"], ["--seed", "0"], ["--repeats", "1000"],
            ["--max-p95", "-1"], ["--max-p95", "NaN"], ["--min-candidate", "-1"],
            ["--max-regression", "1", "--max-delta", "0"],
        ]:
            self.run_cli(*opts, code=2)
        self.run_cli("--max-p95", "1", direction="higher", code=2)
        for kind in ("score", "binary"):
            self.run_cli("--independent", "pair", kind=kind, direction=None, code=2)
            self.run_cli("--max-p95", "1", kind=kind, direction=None, code=2)

    def test_group_test_uses_one_vote_per_group(self):
        groups = ["big"] * 10 + [f"s{i}" for i in range(6)]
        self.write([10] * 16, [11] * 10 + [9] * 6, groups)
        result = self.run_cli("--independent", "group", "--max-regression", "0.25")
        self.assertEqual(result["changes"]["worsened"], 10)
        self.assertEqual(result["sign_test"]["worsened"], 1)
        self.assertEqual(result["sign_test"]["improved"], 6)
        self.assertEqual(result["sign_test"]["p_value"], 1/8)
        self.assertEqual(result["delta"], 0.25)
        self.assertEqual(result["regression_policy"]["max_regression"], "0.25")
        self.assertIn("non-inferiority", result["regression_policy"]["scope"])

    def test_group_interval_matches_materialized_resampling(self):
        groups = [[i + 1] * (i % 3 + 1) for i in range(10)]
        scores = list(itertools.chain.from_iterable(groups))
        ids = [str(i) for i, group in enumerate(groups) for _ in group]
        self.write([5] * len(scores), scores, ids)
        r = self.run_cli("--independent", "group", "--seed", "21", "--repeats", "1000")
        rng = random.Random(21)
        means = []
        for _ in range(1000):
            rows = list(itertools.chain.from_iterable(
                groups[rng.randrange(10)] for _ in range(10)))
            means.append(Fraction(sum(rows), len(rows)) - 5)
        cuts = quantiles(means, n=40, method="inclusive")
        self.assertEqual(r["bootstrap"]["low"], float(cuts[0]))
        self.assertEqual(r["bootstrap"]["high"], float(cuts[-1]))

    def test_zero_cost_reference_and_inclusive_budget(self):
        self.base = EXAMPLES / "cost-base.csv"
        self.trial = EXAMPLES / "cost-trial.csv"
        r = self.run_cli("--max-candidate", "0.003")
        self.assertEqual(r["unit"], "USD")
        self.assertEqual(r["zero_baselines"], 4)
        self.assertIsNone(r["relative_mean_change"])
        self.assertEqual(r["delta"], 0.003)
        self.assertEqual(r["quantiles"]["candidate"]["p95"], "0.0057")
        self.assertEqual(r["changes"], {"improved": 0, "tied": 1, "worsened": 3})
        self.assertEqual(r["exact"], {"baseline_total": "0", "candidate_total": "0.012",
                                     "delta_total": "0.012", "median_delta": "0.003"})
        self.run_cli("--max-candidate", "0.002999999", code=1)
        self.assertIn("undefined", self.run_cli(fmt="markdown"))

    def test_totals_explain_a_failure_hidden_by_floating_point(self):
        self.write(["1000000000"] * 2, ["999999999.999999999", "1000000000"])
        r = self.run_cli("--min-candidate", "1000000000", code=1)
        self.assertEqual(r["baseline_mean"], r["candidate_mean"])
        self.assertEqual(r["exact"], {"baseline_total": "2000000000",
                                     "candidate_total": "1999999999.999999999",
                                     "delta_total": "-0.000000001",
                                     "median_delta": "-0.0000000005"})
        self.assertIn("1999999999.999999999", self.run_cli(fmt="markdown"))

    def test_group_mean_sign_can_oppose_row_majority(self):
        self.write([10] * 7, [9, 9, 20, 8, 11, 9, 11], ["a", "a", "a", "b", "c", "c", "d"])
        lower = self.run_cli("--independent", "group")
        higher = self.run_cli("--independent", "group", direction="higher")
        self.assertEqual(lower["changes"]["improved"], 4)
        self.assertEqual(lower["sign_test"]["improved"], 1)
        self.assertEqual(lower["sign_test"]["worsened"], 2)
        self.assertEqual(higher["sign_test"]["improved"], 2)
        self.assertEqual(higher["sign_test"]["worsened"], 1)
        self.assertEqual(lower["sign_test"]["tied"], 1)
        self.assertEqual(lower["sign_test"]["non_ties"], 3)
        self.assertIn("independent", lower["sign_test"]["null"])
        self.assertEqual(lower["sign_test"]["p_decimal"], higher["sign_test"]["p_decimal"])
        self.assertEqual(lower["exact"], higher["exact"])
