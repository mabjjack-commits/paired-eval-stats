import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
HEADER = "id,metric,unit,value"
SIMPLE = HEADER + "\na,hits,pass,1\nb,hits,pass,0\n"


class CommandTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.a = Path(tmp.name, "a.csv")
        self.b = Path(tmp.name, "b.csv")
        self.write_pair(SIMPLE, SIMPLE)

    def write_pair(self, left, right):
        self.a.write_text(left, encoding="utf-8")
        self.b.write_text(right, encoding="utf-8")

    def invoke(self, *options, code=0, kind="binary", output="json"):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "paired_eval_stats", str(self.a), str(self.b),
             "--kind", kind, "--format", output, *options],
            cwd=ROOT, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        if code == 2:
            self.assertFalse(result.stdout)
            self.assertTrue(result.stderr)
            return result.stderr
        self.assertFalse(result.stderr)
        return json.loads(result.stdout) if output == "json" else result.stdout

    def test_binary_example(self):
        self.a = EXAMPLES / "base.csv"
        self.b = EXAMPLES / "trial.jsonl"
        report = self.invoke("--min-candidate", "0.75", "--min-delta", "0.25")
        self.assertEqual(report["delta"], 0.25)
        self.assertEqual(report["mcnemar"]["p_value"], 0.625)
        self.assertEqual(report["table"], {
            "fail_fail": 1, "fail_pass": 3, "pass_fail": 1, "pass_pass": 3,
        })
        self.assertIsNone(report["bootstrap"])
        md = self.invoke("--max-delta", "0", output="markdown", code=1)
        for text in ["+25 percentage points", "0.625", "FAIL", "Interpretation"]:
            self.assertIn(text, md)
        self.a, self.b = self.b, self.a
        reverse = self.invoke()
        self.assertEqual(reverse["delta"], -0.25)
        self.assertEqual(reverse["mcnemar"], report["mcnemar"])

    def test_csv_extra_carriage_returns_cannot_hide_blank_records(self):
        # csv.reader on an LF-delimited chunk can consume several CR terminators.
        crlf = SIMPLE.replace("\n", "\r\n").encode()
        self.a.write_bytes(crlf)
        self.b.write_bytes(crlf)
        self.assertEqual(self.invoke("--min-delta", "0")["coverage"]["matched"], 2)
        for path, role in ((self.a, "baseline"), (self.b, "candidate")):
            for data in (crlf.replace(b"\r\n", b"\r\r\n", 1),
                         crlf.replace(b"1\r\n", b"1\r\r\n"),
                         crlf[:-2] + b"\r\r"):
                with self.subTest(role=role, data=data):
                    path.write_bytes(data)
                    error = self.invoke("--min-delta", "0", code=2)
                    self.assertIn(role, error)
                    self.assertIn("blank line", error)
            path.write_bytes(crlf)

    def test_no_discordance(self):
        report = self.invoke()
        self.assertEqual(report["mcnemar"]["p_value"], 1)
        self.assertTrue(any("equivalence" in w for w in report["warnings"]))

    def test_missing(self):
        self.write_pair(SIMPLE, SIMPLE.replace("b,hits", "c,hits"))
        self.assertIn("ID sets differ", self.invoke(code=2))
        report = self.invoke("--missing", "drop")
        self.assertEqual(report["coverage"], {
            "matched": 1, "baseline_only": 1, "candidate_only": 1, "missing_policy": "drop",
        })
        self.assertEqual(report["baseline_mean"], 1)
        self.assertIn("bias", report["warnings"][0])
        self.assertIn("strict", self.invoke("--missing", "drop", "--min-delta", "0", code=2))
        self.write_pair(SIMPLE, SIMPLE.replace("a,hits", "x,hits").replace("b,hits", "y,hits"))
        self.assertIn("no matched", self.invoke("--missing", "drop", code=2))

    def test_unmatched_rows_still_validated(self):
        self.write_pair(SIMPLE, SIMPLE + "z,hits,pass,2\n")
        self.assertIn("binary value", self.invoke("--missing", "drop", code=2))

    def test_incompatible_labels(self):
        one = HEADER + "\na,latency,ms,20\n"
        for bad in [one.replace("ms", "sec"), one.replace("latency", "length"),
                    HEADER + ",group\na,latency,ms,20,x\n"]:
            self.write_pair(one, bad)
            self.assertIn("differ", self.invoke(kind="score", code=2))
        grouped = HEADER + ",group\na,latency,ms,20,x\n"
        self.write_pair(grouped, grouped.replace(",x", ",y"))
        self.assertIn("group mismatch", self.invoke(kind="score", code=2))

    def test_grouped_binary_withholds_independence_test(self):
        left = HEADER + ",group\n" + "".join(f"{i},ok,pass,0,s{i//2}\n" for i in range(20))
        self.write_pair(left, left.replace(",0,s", ",1,s"))
        report = self.invoke()
        self.assertEqual(report["table"]["fail_pass"], 20)
        self.assertIsNone(report["mcnemar"])
        self.assertEqual(report["independent_units"], 10)
        self.assertEqual(report["bootstrap"]["low"], 1)

    def test_unequal_groups_and_too_few_units(self):
        left = HEADER + ",group\na,m,ms,0,X\nb,m,ms,0,X\nc,m,ms,0,Y\n"
        self.write_pair(left, left.replace(",0,Y", ",9,Y"))
        report = self.invoke(kind="score")
        self.assertEqual(report["delta"], 3)
        self.assertEqual(report["independent_units"], 2)
        self.assertIsNone(report["bootstrap"])
        self.assertTrue(any("withheld" in w for w in report["warnings"]))

    def test_grouped_example_reproducible_after_shuffle(self):
        lines = [(EXAMPLES / f"{name}.csv").read_text().splitlines()
                 for name in ("before", "after")]
        self.write_pair(*("\n".join(rows) for rows in lines))
        report = self.invoke("--seed", "42", kind="score")
        self.assertEqual(report["delta"], -4.3125)
        self.assertEqual(report["independent_units"], 16)
        self.assertEqual(report["bootstrap"]["seed"], 42)
        self.write_pair(*("\n".join(rows[:1] + rows[:0:-1]) for rows in lines))
        self.assertEqual(report, self.invoke("--seed", "42", kind="score"))
        self.assertNotEqual(report["bootstrap"]["low"],
                            self.invoke("--seed", "43", kind="score")["bootstrap"]["low"])

    def test_ungrouped_score_resamples_paired_deltas(self):
        left = [f"{i},m,points,{i}" for i in range(30)]
        right = [f"{i},m,points,{i+2}" for i in reversed(range(30))]
        self.write_pair("\n".join([HEADER] + left), "\n".join([HEADER] + right))
        report = self.invoke(kind="score")
        self.assertEqual(report["bootstrap"]["low"], 2)
        self.assertEqual(report["bootstrap"]["high"], 2)
        self.assertEqual(report["independent_units"], 30)

    def test_bootstrap_interpolation_preserves_zero_and_sign(self):
        # Sorted IDs 00..05 have delta -x, 06..12 have +y. For seed 4
        # the draws bracketing rank 24.975 contain 10 and 9 negative rows.
        # Their weighted mean is (159*y - 361*x)/520.
        for x, y, expected in [
            ("302.1", "685.9", 0.0),
            ("318000000.000001114", "722000000.000002529", -43 / 520_000_000_000),
        ]:
            left = [x] * 6 + ["0"] * 7
            right = ["0"] * 6 + [y] * 7

            def csv(values):
                return HEADER + "\n" + "".join(
                    f"{i:02},time,ms,{value}\n" for i, value in enumerate(values))

            for kind in ("score", "continuous"):
                with self.subTest(x=x, kind=kind):
                    options = ["--seed", "4", "--repeats", "1000"]
                    if kind == "continuous":
                        options += ["--direction", "lower", "--independent", "pair"]
                    self.write_pair(csv(left), csv(right))
                    report = self.invoke(*options, kind=kind)
                    self.assertEqual(report["bootstrap"]["low"], expected)
                    self.write_pair(csv(right), csv(left))
                    reverse = self.invoke(*options, kind=kind)
                    self.assertEqual(reverse["bootstrap"]["high"], -expected)
                    self.assertEqual(reverse["bootstrap"]["low"], -report["bootstrap"]["high"])

    def test_distinct_bootstrap_endpoints_round_to_one_float(self):
        # Seed 4 draws 2 and 8 copies of the smaller value at the two
        # percentile cutoffs. The exact interval has width 6e-10.
        def rows(values):
            return HEADER + "\n" + "".join(
                f"{i},time,ms,{value}\n" for i, value in enumerate(values))

        zero = rows([0] * 10)
        near = rows(["999999999.999999999"] * 5 + [1000000000] * 5)
        for kind in ("score", "continuous"):
            options = ["--seed", "4", "--repeats", "1000"]
            if kind == "continuous":
                options += ["--direction", "lower", "--independent", "pair"]
            for left, right, endpoint in [(zero, near, 1e9), (near, zero, -1e9)]:
                with self.subTest(kind=kind, endpoint=endpoint):
                    self.write_pair(left, right)
                    report = self.invoke(*options, kind=kind)
                    interval = report["bootstrap"]
                    self.assertIsNotNone(interval)
                    self.assertEqual((interval["low"], interval["high"]), (endpoint, endpoint))
                    markdown = self.invoke(*options, kind=kind, output="markdown")
                    for text in (" ".join(report["warnings"]), markdown):
                        self.assertIn("same float", text)
                        self.assertNotIn("Collapsed interval", text)
                        self.assertNotIn("Degenerate bootstrap", text)

    def test_exact_threshold_with_large_offset(self):
        left = HEADER + "\na,m,ms,999999999.999999999"
        right = HEADER + "\na,m,ms,1000000000"
        self.write_pair(left, right)
        report = self.invoke("--max-candidate", "999999999.999999999",
                             "--min-delta", "0.000000001", kind="score", code=1)
        self.assertEqual(report["delta"], 1e-9)
        self.assertEqual(report["gates"][0]["threshold"], "999999999.999999999")
        self.assertFalse(report["gates"][0]["passed"])
        self.assertTrue(report["gates"][1]["passed"])

    def test_invalid_flags(self):
        for options in [
            ["--max-delta", "-1", "--min-delta", "0"], ["--min-delta", "NaN"],
            ["--min-candidate", "75"], ["--repeats", "50001"],
            ["--seed", "-1"], ["--repeats", "999"], ["--seed", "0"],
        ]:
            with self.subTest(options=options):
                self.invoke(*options, code=2)

    def test_duplicate_gate_never_overrides_an_earlier_bound(self):
        self.a = EXAMPLES / "base.csv"
        self.b = EXAMPLES / "trial.jsonl"
        for flag, strict, loose in [
            ("--min-candidate", "0.8", "0.7"), ("--max-candidate", "0.7", "0.8"),
            ("--min-delta", "0.3", "0.2"), ("--max-delta", "0.2", "0.3"),
        ]:
            with self.subTest(flag=flag):
                self.invoke(flag, strict, code=1)
                self.invoke(flag, loose)
                for options in [(flag, strict, flag, loose),
                                (f"{flag}={loose}", flag, strict),
                                (flag, loose, f"{flag}={loose}")]:
                    error = self.invoke(*options, code=2)
                    self.assertIn(flag, error)
                    self.assertIn("only once", error)

    def test_distinct_gates_still_combine(self):
        report = self.invoke("--min-candidate", "0.5", "--max-candidate", "0.5",
                             "--min-delta=0", "--max-delta=0")
        self.assertEqual(len(report["gates"]), 4)
        self.assertTrue(all(g["passed"] for g in report["gates"]))

    def test_group_warning_independent_of_interval_eligibility(self):
        for sizes, dominant, eligible in [
            ([3] + [1] * 9, False, True),  # exactly 25%, exactly 10 groups
            ([4] + [1] * 9, True, True),
            ([3, 2] + [1] * 7, False, False),  # exactly 25%, 9 groups
            ([4] + [1] * 8, True, False),
            ([1], True, False),
        ]:
            for kind, unit in [("score", "ms"), ("binary", "pass")]:
                with self.subTest(sizes=sizes, kind=kind):
                    data = HEADER + ",group\n" + "".join(
                        f"{i}-{j},test,{unit},0,s{i}\n"
                        for i, size in enumerate(sizes) for j in range(size)
                    )
                    self.write_pair(data, data)
                    report = self.invoke(kind=kind)
                    notes = " ".join(report["warnings"])
                    self.assertEqual("over 25%" in notes, dominant)
                    self.assertEqual("interval withheld" in notes, not eligible)
                    self.assertEqual(report["bootstrap"] is not None, eligible)
                    self.assertIsNone(report["mcnemar"])

    def test_tiny_ungrouped_sample_has_no_group_warning(self):
        self.write_pair(SIMPLE.replace("pass", "ms"), SIMPLE.replace("pass", "ms"))
        result = self.invoke(kind="score", output="markdown")
        self.assertIn("interval withheld", result)
        self.assertNotIn("over 25%", result)

    def test_group_warning_uses_matched_rows_only(self):
        data = HEADER + ",group\n" + "".join(
            f"{i},m,ms,0,s{max(i-2, 0)}\n" for i in range(12)
        )
        self.write_pair(data, data.rsplit("11,m", 1)[0])
        report = self.invoke("--missing", "drop", kind="score")
        self.assertEqual(report["coverage"]["matched"], 11)
        self.assertTrue(any("over 25%" in w for w in report["warnings"]))
        self.assertIsNone(report["bootstrap"])

    def test_direction_is_exact_raw_delta_policy(self):
        for direction, candidate, bound, threshold in [
            ("higher", "1.999999999", "min_delta", "-0.000000001"),
            ("lower", "2.000000001", "max_delta", "0.000000001"),
        ]:
            with self.subTest(direction=direction):
                self.write_pair(HEADER + "\na,m,points,2", HEADER + f"\na,m,points,{candidate}")
                opts = ["--direction", direction, "--max-regression", "0.000000001"]
                report = self.invoke(*opts, kind="score")
                policy = report.pop("regression_policy")
                self.assertEqual(policy["direction"], direction)
                self.assertIn("does not establish", policy["scope"])
                raw = self.invoke("--" + bound.replace("_", "-"), threshold, kind="score")
                self.assertEqual(report, raw)
                self.invoke(*opts[:3], "0", kind="score", code=1)
                self.a, self.b = self.b, self.a
                self.invoke(*opts[:3], "0", kind="score")

    def test_direction_does_not_change_paired_inference(self):
        self.a = EXAMPLES / "after.csv"
        self.b = EXAMPLES / "before.csv"
        opts = ["--direction", "lower", "--max-regression", "4.3125", "--seed", "42"]
        report = self.invoke(*opts, kind="score")
        self.assertEqual(report["delta"], 4.3125)
        self.assertEqual(report["bootstrap"], self.invoke("--seed", "42", kind="score")["bootstrap"])
        self.invoke(*opts, "--max-candidate", "150", kind="score", code=1)
        md = self.invoke(*opts, kind="score", output="markdown")
        self.assertIn("Lower is better", md)
        self.assertIn("does not establish statistical non-inferiority", md)

    def test_binary_direction_uses_fractional_margin(self):
        self.a = EXAMPLES / "trial.jsonl"
        self.b = EXAMPLES / "base.csv"
        opts = ["--direction", "higher", "--max-regression"]
        report = self.invoke(*opts, "0.25")
        self.assertEqual(report["gates"], [
            {"rule": "min_delta", "threshold": "-0.25", "passed": True}
        ])
        self.assertEqual(report["mcnemar"]["p_value"], 0.625)
        self.invoke(*opts, "0.249999999", code=1)

    def test_direction_rejects_ambiguous_or_invalid_policy(self):
        opts = ["--direction", "higher", "--max-regression", "0"]
        for args in [
            opts[:2], opts[2:], opts + ["--direction=lower"],
            opts + ["--max-regression=0"], opts + ["--min-delta", "0"],
            opts + ["--max-delta", "0"], opts + ["--missing", "drop"],
            ["--direction", "lower", "--max-regression", "0"],
            *[opts[:3] + [m] for m in ["-0.01", "1.000000001", "NaN", "1e-3"]],
        ]:
            with self.subTest(args=args):
                self.invoke(*args, code=2)
