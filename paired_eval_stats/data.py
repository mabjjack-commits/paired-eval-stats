"""Read and validate one complete evaluation before attempting any matching."""

import csv
import json
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

MAX_ROWS = 20_000
MAX_FILE = 16 * 1024 * 1024
MAX_LINE = 8192
SCALE = 1_000_000_000
FIELDS = {"id", "value", "metric", "unit"}


class InputError(ValueError):
    """A validation failure that the CLI can show without a traceback."""


class NumberToken(str):
    """Preserve the exact JSON number spelling and distinguish it from a string."""


@dataclass(frozen=True)
class Row:
    value: int
    group: Optional[str]


@dataclass
class Run:
    metric: str
    unit: str
    grouped: bool
    rows: Dict[str, Row]


def fixed(token: str, max_abs: int = 1_000_000_000) -> int:
    """Scale plain decimals to integers for exact differencing and gate decisions."""
    if not re.fullmatch(r"-?(?:0|[1-9][0-9]{0,9})(?:\.[0-9]{1,9})?", token):
        raise InputError("expected a plain decimal with at most 9 fractional digits")
    whole, _, fraction = token.lstrip("-").partition(".")
    magnitude = int(whole) * SCALE + int(fraction.ljust(9, "0"))
    if magnitude > max_abs * SCALE:
        raise InputError(f"absolute value exceeds {max_abs}")
    return -magnitude if token.startswith("-") else magnitude


def _label(row, key):
    value = row[key]
    if (type(value) is not str or not 1 <= len(value) <= 128
            or not all(c.isalnum() or c in "._-:/" for c in value)):
        raise InputError(f"invalid {key} label")
    return value


def _unique_object(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise InputError("duplicate JSON key")
        obj[key] = value
    return obj


def _nonfinite(token):
    raise InputError("non-finite JSON number")


def _parse_object(line):
    obj = json.loads(line, parse_int=NumberToken, parse_float=NumberToken,
                     parse_constant=_nonfinite, object_pairs_hook=_unique_object)
    if type(obj) is not dict:
        raise InputError("expected a JSON object")
    return obj


def _parse_csv(line):
    # Binary readline splits only on LF. csv.reader([line]) would swallow
    # extra CR terminators, hiding an empty record before CRLF or at EOF.
    if "\r" in line.removesuffix("\n").removesuffix("\r"):
        raise InputError("blank line or embedded carriage return in CSV")
    return next(csv.reader([line], strict=True))


def _schema(names):
    keys = set(names)
    if len(keys) != len(names) or keys not in (FIELDS, FIELDS | {"group"}):
        raise InputError("expected exactly id, metric, unit, value and optional group")
    return "group" in keys


def read_run(path: Path, kind: str, role: str) -> Run:
    suffix = path.suffix.lower()
    if suffix not in (".csv", ".jsonl"):
        raise InputError(f"{role}: expected a .csv or .jsonl file")
    is_csv = suffix == ".csv"
    run = None
    line_no = 0
    total = 0
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE:
            raise InputError("expected a regular file of at most 16 MiB")
        with path.open("rb") as source:
            while True:
                raw = source.readline(MAX_LINE + 1)
                if not raw:
                    break
                line_no += 1
                total += len(raw)
                if len(raw) > MAX_LINE or total > MAX_FILE:
                    raise InputError("line exceeds 8192 bytes or file exceeds 16 MiB")
                line = raw.decode("utf-8-sig" if line_no == 1 else "utf-8")
                if not line.strip():
                    raise InputError("blank line")
                if is_csv:
                    cells = _parse_csv(line)
                    if line_no == 1:
                        header = cells
                        _schema(header)
                        continue
                    if len(cells) != len(header):
                        raise InputError("wrong CSV field count")
                    obj = dict(zip(header, cells))
                else:
                    obj = _parse_object(line)

                grouped = _schema(obj)
                item = _label(obj, "id")
                metric = _label(obj, "metric")
                unit = _label(obj, "unit")
                group = _label(obj, "group") if grouped else None
                if run is None:
                    run = Run(metric, unit, grouped, {})
                if (metric, unit, grouped) != (run.metric, run.unit, run.grouped):
                    raise InputError("mixed metrics, units or group schemas")
                if item in run.rows:
                    raise InputError(f"duplicate id {item!r}")
                if len(run.rows) >= MAX_ROWS:
                    raise InputError(f"more than {MAX_ROWS} rows")
                if (kind == "binary") != (unit == "pass"):
                    raise InputError("unit 'pass' is required and reserved for binary data")
                value = obj["value"]
                if not is_csv and type(value) is not NumberToken:
                    raise InputError("value must be a JSON number")
                if kind == "binary" and value not in ("0", "1"):
                    raise InputError("binary value must be exactly 0 or 1")
                scaled = fixed(value)
                if kind == "continuous" and scaled < 0:
                    raise InputError("continuous measurements must be nonnegative")
                run.rows[item] = Row(scaled, group)
    except (InputError, OSError, UnicodeError, csv.Error, json.JSONDecodeError,
            RecursionError) as exc:
        detail = exc.strerror if isinstance(exc, OSError) else str(exc)
        raise InputError(f"{role} line {line_no}: {detail}") from exc
    if run is None:
        raise InputError(f"{role}: no data rows")
    return run


def match(a: Run, b: Run, missing: str) -> Tuple[list, dict]:
    if (a.metric, a.unit, a.grouped) != (b.metric, b.unit, b.grouped):
        raise InputError("baseline and candidate differ in metric, unit or group schema")
    common = sorted(a.rows.keys() & b.rows.keys())
    coverage = {
        "matched": len(common),
        "baseline_only": len(a.rows) - len(common),
        "candidate_only": len(b.rows) - len(common),
        "missing_policy": missing,
    }
    if not common:
        raise InputError("no matched IDs")
    if missing == "error" and (coverage["baseline_only"] or coverage["candidate_only"]):
        raise InputError(
            f"ID sets differ ({coverage['baseline_only']} baseline only, "
            f"{coverage['candidate_only']} candidate only). "
            "Use --missing drop only if complete-case analysis is appropriate."
        )
    pairs = []
    for item in common:
        left, right = a.rows[item], b.rows[item]
        if left.group != right.group:
            raise InputError(f"group mismatch for id {item!r}")
        pairs.append((left, right))
    return pairs, coverage
