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
