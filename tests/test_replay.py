"""Replay the two synthetic 0.2.0 reports from 7396a1c, changing producer metadata only."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

from paired_eval_stats import __version__

ROOT = Path(__file__).resolve().parents[1]


class ReportCompatibility(unittest.TestCase):
    def run_tool(self, *args):
        return subprocess.check_output(
            [sys.executable, "-B", "-m", "paired_eval_stats", *args],
            cwd=ROOT, text=True, timeout=15,
        )

    def test_version_and_help(self):
        self.assertEqual(self.run_tool("--version").strip(), f"paired-eval-stats {__version__}")
        help_text = self.run_tool("--help")
        for token in ("binary", "score", "continuous", "--independent", "--max-p95"):
            self.assertIn(token, help_text)

    def check_replay(self, kind, *args):
        reference = ROOT / "tests" / "fixtures" / f"{kind}-0.2.0.json"
        previous = reference.read_text(encoding="utf-8")
        current = self.run_tool(*args, "--kind", kind, "--format", "json")
        self.assertEqual(json.loads(previous)["tool_version"], "0.2.0")
        self.assertEqual(json.loads(current)["schema_version"], 1)
        self.assertEqual(current, previous.replace(
            '"tool_version": "0.2.0"', f'"tool_version": "{__version__}"'
        ))

    def test_binary_replay(self):
        self.check_replay("binary", "examples/base.csv", "examples/trial.jsonl")

    def test_score_replay(self):
        self.check_replay("score", "examples/before.csv", "examples/after.csv", "--seed", "42")
