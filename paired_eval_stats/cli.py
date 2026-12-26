"""Command-line interface and standalone Markdown rendering."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .data import InputError, SCALE, fixed, read_run
from .stats import compare


def _parser():
    parser = argparse.ArgumentParser(
        prog="paired-eval-stats", allow_abbrev=False,
        description="Compare two runs on identical IDs. Delta = candidate - baseline.",
        epilog="Columns: id,metric,unit,value[,group]. Binary uses unit pass and 0/1.",
    )
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    parser.add_argument("baseline", type=Path, help="baseline .csv or .jsonl")
    parser.add_argument("candidate", type=Path, help="candidate .csv or .jsonl")
    parser.add_argument("--kind", choices=["binary", "score"], required=True)
    parser.add_argument("--missing", choices=["error", "drop"], default="error",
                        help="require identical IDs (default) or explicitly keep intersection")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    parser.add_argument("--seed", type=int, help="bootstrap seed, 0..4294967295 (default 0)")
    parser.add_argument("--repeats", type=int, help="bootstrap draws of a full sample, 1000..50000 (default 2000)")
    gates = parser.add_argument_group("inclusive gates on observed means (exit 1 on failure)")
    for target in ("candidate", "delta"):
        for side in ("min", "max"):
            gates.add_argument(f"--{side}-{target}", metavar="VALUE",
                               help=f"{side}imum {target} in raw units (binary rates as fractions)")
    return parser


def _limits(args):
    limits = {}
    for target in ("candidate", "delta"):
        low, high = f"min_{target}", f"max_{target}"
        for key in (low, high):
            token = getattr(args, key)
            if token is not None:
                try:
                    max_abs = 2_000_000_000 if target == "delta" else 1_000_000_000
                    limits[key] = fixed(token, max_abs)
                except InputError as exc:
                    raise InputError(f"{key}: {exc}") from exc
                if args.kind == "binary":
                    minimum = 0 if target == "candidate" else -SCALE
                    if not minimum <= limits[key] <= SCALE:
                        raise InputError(f"{key}: binary gates require fractions in range")
        if low in limits and high in limits and limits[low] > limits[high]:
            raise InputError(f"{low} exceeds {high}")
    return limits


def analyze(args):
    if args.seed is not None and not 0 <= args.seed <= 2**32 - 1:
        raise InputError("--seed must be in 0..4294967295")
    if args.repeats is not None and not 1000 <= args.repeats <= 50_000:
        raise InputError("--repeats must be in 1000..50000")
    limits = _limits(args)
    if limits and args.missing == "drop":
        raise InputError("gates require strict matching. Remove --missing drop.")
    a = read_run(args.baseline, args.kind, "baseline")
    b = read_run(args.candidate, args.kind, "candidate")
    if (args.kind == "binary" and not a.grouped
            and (args.seed is not None or args.repeats is not None)):
        raise InputError("bootstrap options do not apply to ungrouped binary data")
    return compare(a, b, args.kind, args.missing, args.repeats or 2000, args.seed or 0, limits)


def markdown(report):
    c = report["coverage"]
    lines = [
        f"# Paired comparison of `{report['metric']}` ({report['unit']})",
        "",
        f"Matched **{c['matched']}** IDs using `{c['missing_policy']}` policy. "
        f"Baseline only {c['baseline_only']}, candidate only {c['candidate_only']}.",
        f"Assumed independent units ({report['independence_unit']}) = {report['independent_units']}.",
        "",
        "| Baseline mean | Candidate mean | Paired delta |",
        "| ---: | ---: | ---: |",
        f"| {report['baseline_mean']} | {report['candidate_mean']} | {report['delta']:+} |",
        "",
        f"Delta is the {report['estimand']}.",
    ]
    if report["table"]:
        t = report["table"]
        lines.extend([
            f"Pass rates are fractions. Change = {report['delta'] * 100:+.6g} percentage points.",
            "",
            "| Baseline / candidate | Fail | Pass |",
            "| --- | ---: | ---: |",
            f"| Fail | {t['fail_fail']} | {t['fail_pass']} |",
            f"| Pass | {t['pass_fail']} | {t['pass_pass']} |",
        ])
    test = report["mcnemar"]
    if test:
        lines.extend(["", f"Exact two-sided McNemar p = **{test['p_decimal']}** "
                      f"({test['discordant']} discordant pairs)."])
    interval = report["bootstrap"]
    if interval:
        lines.extend(["", f"95% percentile bootstrap interval for delta = "
                      f"**[{interval['low']}, {interval['high']}]** "
                      f"({interval['repeats']} replicates, seed {interval['seed']})."])
    if report["gates"]:
        lines.extend(["", "## Observed-value gates", ""])
        for gate in report["gates"]:
            result = "PASS" if gate["passed"] else "FAIL"
            lines.append(f"- **{result}** `{gate['rule']}` = {gate['threshold']}")
    lines.extend(["", "## Interpretation", "", report["scope"], ""])
    lines.extend("- " + warning for warning in report["warnings"])
    return "\n".join(lines).rstrip()


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        report = analyze(args)
    except InputError as exc:
        print(f"paired-eval-stats: {exc}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    else:
        print(markdown(report))
    return int(any(not gate["passed"] for gate in report["gates"]))
