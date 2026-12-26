"""Command-line interface and standalone Markdown rendering."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__, continuous
from .data import InputError, SCALE, fixed, read_run
from .stats import compare


class _Once(argparse.Action):
    """Reject repeated policy flags, including --flag=value and mixed spellings."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            raise argparse.ArgumentError(self, "may be specified only once")
        setattr(namespace, self.dest, values)


def _parser():
    parser = argparse.ArgumentParser(
        prog="paired-eval-stats", allow_abbrev=False,
        description="Compare two runs on identical IDs. Delta = candidate - baseline.",
        epilog="Columns: id,metric,unit,value[,group]. Binary uses unit pass and 0/1. "
               "Exit 0: gates pass or absent. Exit 1: gate failed. Exit 2: invalid request.",
    )
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    parser.add_argument("baseline", type=Path, help="baseline .csv or .jsonl")
    parser.add_argument("candidate", type=Path, help="candidate .csv or .jsonl")
    parser.add_argument("--kind", action=_Once, choices=["binary", "score", "continuous"],
                        required=True, help="binary: pass/fail, score: signed, "
                        "continuous: nonnegative with explicit direction")
    parser.add_argument("--missing", action=_Once, choices=["error", "drop"],
                        help="require identical IDs (default) or explicitly keep intersection")
    parser.add_argument("--format", action=_Once, choices=["markdown", "json"], help="default markdown")
    parser.add_argument("--seed", action=_Once, type=int, help="bootstrap seed, 0..4294967295 (default 0)")
    parser.add_argument("--repeats", action=_Once, type=int,
                        help="1000..50000 bootstrap replicates (continuous: opt in, otherwise 2000)")
    gates = parser.add_argument_group("inclusive observed-value gates (each once, exit 1 on failure)")
    for target in ("candidate", "delta"):
        for side in ("min", "max"):
            gates.add_argument(f"--{side}-{target}", action=_Once, metavar="VALUE",
                               help=f"{side}imum {target} in raw units (binary rates as fractions)")
    gates.add_argument("--direction", action=_Once, choices=["higher", "lower"],
                       help="required for continuous measurements or --max-regression")
    gates.add_argument("--max-regression", action=_Once, metavar="MARGIN",
                       help="allowed worsening in raw units, used instead of delta bounds")
    measurements = parser.add_argument_group("continuous measurements only")
    measurements.add_argument("--independent", action=_Once, choices=["pair", "group"],
                              help="declare independent units for the exact sign test. "
                                   "Add --repeats to bootstrap the paired mean.")
    measurements.add_argument("--max-p95", action=_Once, metavar="VALUE",
                              help="inclusive cap on candidate p95, lower-is-better only")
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
                if args.kind == "continuous" and target == "candidate" and limits[key] < 0:
                    raise InputError(f"{key}: candidate bound must be nonnegative")
                if args.kind == "binary":
                    minimum = 0 if target == "candidate" else -SCALE
                    if not minimum <= limits[key] <= SCALE:
                        raise InputError(f"{key}: binary gates require fractions in range")
        if low in limits and high in limits and limits[low] > limits[high]:
            raise InputError(f"{low} exceeds {high}")
    if args.kind == "continuous":
        if args.direction is None:
            raise InputError("--kind continuous requires --direction higher or lower")
        if args.max_regression is None:
            return limits
    if (args.direction is None) != (args.max_regression is None):
        raise InputError("--direction and --max-regression must be specified together")
    if args.direction is not None:
        if "min_delta" in limits or "max_delta" in limits:
            raise InputError("--max-regression cannot be combined with explicit delta bounds")
        if args.kind == "binary" and args.direction != "higher":
            raise InputError("binary pass rates require --direction higher")
        try:
            margin = fixed(args.max_regression, 2_000_000_000)
        except InputError as exc:
            raise InputError(f"--max-regression: {exc}") from exc
        if margin < 0 or (args.kind == "binary" and margin > SCALE):
            raise InputError("--max-regression must be nonnegative and at most 1 for pass rates")
        # Keep delta signed and reuse the exact integer gate comparison.
        if args.direction == "higher":
            limits["min_delta"] = -margin
        else:
            limits["max_delta"] = margin
    return limits


def _measurement_options(args):
    if args.kind != "continuous":
        if args.independent is not None or args.max_p95 is not None:
            raise InputError("--independent and --max-p95 are for --kind continuous only")
        return None
    if args.repeats is not None and args.independent is None:
        raise InputError("continuous bootstrap requires --independent pair or group")
    if args.seed is not None and args.repeats is None:
        raise InputError("continuous --seed requires explicit --repeats")
    if args.max_p95 is None:
        return None
    cap = fixed(args.max_p95)
    if args.direction != "lower" or cap < 0:
        raise InputError("--max-p95 requires --direction lower and a nonnegative cap")
    return cap


def analyze(args):
    args.missing = args.missing or "error"
    if args.seed is not None and not 0 <= args.seed <= 2**32 - 1:
        raise InputError("--seed must be in 0..4294967295")
    if args.repeats is not None and not 1000 <= args.repeats <= 50_000:
        raise InputError("--repeats must be in 1000..50000")
    limits = _limits(args)
    cap = _measurement_options(args)
    if (limits or cap is not None) and args.missing == "drop":
        raise InputError("gates require strict matching. Remove --missing drop.")
    a = read_run(args.baseline, args.kind, "baseline")
    b = read_run(args.candidate, args.kind, "candidate")
    if args.kind == "continuous":
        report = continuous.compare_continuous(
            a, b, direction=args.direction, missing=args.missing, independent=args.independent,
            repeats=args.repeats, seed=args.seed or 0, limits=limits, max_p95=cap,
        )
    else:
        if (args.kind == "binary" and not a.grouped
                and (args.seed is not None or args.repeats is not None)):
            raise InputError("bootstrap options do not apply to ungrouped binary data")
        report = compare(a, b, args.kind, args.missing, args.repeats or 2000, args.seed or 0, limits)
    if args.max_regression is not None:
        report["regression_policy"] = {
            "direction": args.direction,
            "max_regression": args.max_regression,
            "scope": "Observed means only. Passing does not establish statistical non-inferiority.",
        }
    return report


def markdown(report):
    if report["kind"] == "continuous":
        return continuous.markdown(report)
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
        policy = report.get("regression_policy")
        if policy:
            lines.extend([
                f"{policy['direction'].capitalize()} is better. Allowed worsening = "
                f"{policy['max_regression']} in raw units. {policy['scope']}", "",
            ])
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
