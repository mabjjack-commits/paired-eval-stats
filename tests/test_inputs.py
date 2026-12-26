import json
import tempfile
import unittest
from pathlib import Path

from paired_eval_stats.data import InputError, MAX_FILE, MAX_ROWS, fixed, read_run


class ValidationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.csv = Path(tmp.name, "rows.csv")
        self.jsonl = self.csv.with_suffix(".jsonl")

    def test_bad_csv(self):
        header = "id,metric,unit,value\n"
        line = "a,hits,pass,1\n"
        for blob in [
            "", header, "id,id,unit,value\n" + line, header + line + line,
            header + "a,hits,pass,1,extra\n", header + "a,hits,pass\n",
            header + 'a,hits,pass,"1', header + "\n", header + ",hits,pass,1",
            header + "a,hits,pass,0.0", header + "a,hits,pass,2",
            header + "a,hits,pass,true", header + "a,hits,pass, 1",
            header + "a,hits,pass,1e0", header + "a,hits,points,1",
            header + "a ,hits,pass,1", header + line + "b,other,pass,1",
            header + line + "b,hits,ratio,1", header + "x" * 8193,
            header + "\x00,hits,pass,1",
        ]:
            with self.subTest(blob=blob[:90]):
                self.csv.write_bytes(blob.encode())
                with self.assertRaises(InputError):
                    read_run(self.csv, "binary", "baseline")

    def test_bad_json(self):
        start = '{"id":"x","metric":"latency","unit":"ms","value":'
        good = start + "1}"
        tokens = ["true", "false", "null", "NaN", "-Infinity", "Infinity", '"1"',
                  "1e3", "1.0000000001", "1" * 5000, "{}", "[]", "[" * 1500 + "]" * 1500]
        for blob in [start + t + "}" for t in tokens] + [
            good + "\n" + good,
            good + '\n{"id":"y","unit":"ms","metric":"latency","value":0,"group":"g"}',
            good.replace('"x"', '123'), good.replace('"x"', 'null'),
            good.replace('"ms"', '"pass"'), start + '1,"id":"other"}',
            start + '1,"other":1}', good + "x", "[]", "{}", "[", "\n",
        ]:
            with self.subTest(blob=blob[:90]):
                self.jsonl.write_bytes(blob.encode())
                with self.assertRaises(InputError):
                    read_run(self.jsonl, "score", "baseline")

    def test_valid_unicode_and_decimal(self):
        row = dict(id="问题-1", metric="时延", unit="ms", value=-0.125, group="会话-1")
        self.jsonl.write_bytes(json.dumps(row).encode("utf-8-sig"))
        run = read_run(self.jsonl, "score", "candidate")
        self.assertEqual(run.rows["问题-1"].value, -125000000)
        self.assertEqual(run.rows["问题-1"].group, "会话-1")
        self.csv.write_bytes(b"\xef\xbb\xbfvalue,id,unit,metric\r\n1,01,pass,hits\r\n")
        self.assertIn("01", read_run(self.csv, "binary", "baseline").rows)

    def test_invalid_encoding_missing_and_suffix(self):
        self.csv.write_bytes(b"\xff")
        for path in [self.csv, self.jsonl, self.csv.with_suffix(".txt")]:
            with self.assertRaises(InputError):
                read_run(path, "score", "candidate")

    def test_number_bounds(self):
        self.assertEqual(fixed("-1000000000.000000000"), -10**18)
        self.assertEqual(fixed("0.000000001"), 1)
        for token in ["+2", "01", "1000000000.000000001", "-1000000001", ".7",
                      "１２", " 1", "nan", "inf", "1."]:
            with self.assertRaises(InputError):
                fixed(token)

    def test_size_limits(self):
        with self.csv.open("wb") as f:
            f.truncate(MAX_FILE + 1)
        with self.assertRaisesRegex(InputError, "16 MiB"):
            read_run(self.csv, "binary", "baseline")
        with self.csv.open("w", encoding="utf-8") as f:
            f.write("id,metric,unit,value\n")
            for i in range(MAX_ROWS + 1):
                f.write(f"{i},ok,pass,1\n")
        with self.assertRaisesRegex(InputError, "20000"):
            read_run(self.csv, "binary", "baseline")
