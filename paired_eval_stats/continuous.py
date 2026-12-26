"""Nonnegative measurements. Descriptive by default, conditional inference by opt-in."""

from . import __version__
from .data import InputError, SCALE, match
from .stats import MIN_UNITS, _blocks, _gates, _two_sided_binomial, bootstrap


def _rank100(ordered, percentile):
    """Return 100 times a linearly interpolated order statistic, without rounding."""
    lo, rem = divmod((len(ordered) - 1) * percentile, 100)
    if not rem:
        return ordered[lo] * 100
    return ordered[lo] * (100 - rem) + ordered[lo + 1] * rem


def _quantiles(values):
    ordered = sorted(values)
    return {f"p{q}": _rank100(ordered, q) for q in (50, 95, 99)}


def _decimal100(value):
    # Quantile numerators are in hundredths of the smallest input unit.
    whole, part = divmod(abs(value), 100 * SCALE)
    sign = "-" if value < 0 else ""
    digits = len(str(100 * SCALE)) - 1
    return f"{sign}{whole}.{part:0{digits}d}".rstrip("0").rstrip(".")


def _changes(values, direction):
    up = down = ties = 0
    for value in values:
        if value > 0:
            up += 1
        elif value < 0:
            down += 1
        else:
            ties += 1
    improved, worsened = (up, down) if direction == "higher" else (down, up)
    return {"improved": improved, "worsened": worsened, "tied": ties}


def _signs(counts, unit, warnings):
    wins, losses = counts["improved"], counts["worsened"]
    n = wins + losses
    result = {
        "unit": unit,
        "target": "group mean difference" if unit == "group" else "paired difference",
        "null": "conditional on the non-tied units, signs are independent and "
                "each has improvement probability 1/2",
        "alternative": "two-sided",
        "non_ties": n,
        "status": "ok" if n else "no_non_ties",
        "p_value": None,
        "p_decimal": None,
        **counts,
    }
    if not n:
        warnings.append("All sampling units tied. No informative signs for the test.")
        return result
    if n < 10:
        warnings.append("Fewer than 10 non-tied units. The exact sign test has limited resolution.")
    p = _two_sided_binomial(wins, losses)
    result.update(p_decimal=str(p), p_value=float(p) or None)
    return result


def compare_continuous(a, b, *, direction, missing, independent, repeats, seed,
                       limits, max_p95):
    pairs, coverage = match(a, b, missing)
    unit = "group" if a.grouped else "pair"
    if independent is not None and independent != unit:
        raise InputError(f"this input requires --independent {unit} for inference")
    blocks = _blocks(pairs, a.grouped)
    n = len(pairs)
    left = [x.value for x, _ in pairs]
    right = [x.value for _, x in pairs]
    differences = [y - x for x, y in zip(left, right)]
    baseline, candidate = sum(left), sum(right)
    shift = candidate - baseline
    before, after = _quantiles(left), _quantiles(right)
    median = _rank100(sorted(differences), 50)
    warnings = []
    if coverage["baseline_only"] or coverage["candidate_only"]:
        warnings.append("Unmatched IDs excluded. Selective missingness may bias the result.")
    if a.grouped and 4 * max(size for _, size in blocks) > n:
        warnings.append("One group contains over 25% of rows. Check its influence.")
    if len(blocks) < MIN_UNITS:
        warnings.append("Fewer than 10 units. Treat summaries as exploratory.")
    if n < 100:
        warnings.append("Fewer than 100 pairs. Tail quantiles can depend on a single observation.")
    if not baseline:
        warnings.append("Zero baseline mean. Relative mean change is undefined.")
    if shift and baseline / (n * SCALE) == candidate / (n * SCALE):
        warnings.append("Rounded means coincide. Delta and gates use the original scaled integers.")

    gates = _gates(limits, candidate, shift, n)
    if max_p95 is not None:
        gates.append({
            "rule": "max_p95",
            "threshold": _decimal100(100 * max_p95),
            "observed": _decimal100(after["p95"]),
            "passed": after["p95"] <= 100 * max_p95,
        })

    test = interval = None
    if independent is None:
        warnings.append("Independence unspecified. No sign test or confidence interval.")
    else:
        # The sign of a group's sum equals that of its mean, even with unequal sizes.
        counts = _changes((total for total, _ in blocks), direction)
        test = _signs(counts, unit, warnings)
        if repeats is not None:
            interval = bootstrap(blocks, repeats, seed, warnings)
            if interval and interval["low"] == interval["high"]:
                interval = None
                warnings.append("Degenerate bootstrap interval withheld.")

    return {
        "kind": "continuous",
        "schema_version": 1,
        "tool_version": __version__,
        "metric": a.metric,
        "unit": a.unit,
        "direction": direction,
        "coverage": coverage,
        "groups": len(blocks) if a.grouped else None,
        "independence_unit": independent,
        "independent_units": len(blocks) if independent else None,
        "estimand": "row-weighted mean of candidate minus baseline on matched IDs",
        "baseline_mean": baseline / (n * SCALE),
        "candidate_mean": candidate / (n * SCALE),
        "delta": shift / (n * SCALE),
        "median_delta": median / (100 * SCALE),
        "relative_mean_change": shift / baseline if baseline else None,
        "exact": {
            "baseline_total": _decimal100(100 * baseline),
            "candidate_total": _decimal100(100 * candidate),
            "delta_total": _decimal100(100 * shift),
            "median_delta": _decimal100(median),
        },
        "zero_baselines": left.count(0),
        "changes": _changes(differences, direction),
        "quantiles": {
            "method": "linear interpolation at zero-based rank (n-1)*q",
            "baseline": {k: _decimal100(v) for k, v in before.items()},
            "candidate": {k: _decimal100(v) for k, v in after.items()},
        },
        "sign_test": test,
        "bootstrap": interval,
        "gates": gates,
        "warnings": warnings,
        "scope": (
            "Observed-value gates do not establish statistical non-inferiority. "
            "A sign test concerns direction among non-ties, not mean or tail changes. "
            "Inference requires independent representative units."
        ),
    }


def markdown(r):
    c = r["coverage"]
    q = r["quantiles"]
    x = r["changes"]
    exact = r["exact"]
    rel = r["relative_mean_change"]
    relative = "undefined" if rel is None else f"{rel * 100:+.10g}%"
    lines = [
        f"# Paired measurements of `{r['metric']}` (`{r['unit']}`)",
        "",
        f"Matched **{c['matched']}** IDs with `{c['missing_policy']}` policy. "
        f"Baseline only {c['baseline_only']}, candidate only {c['candidate_only']}.",
        f"{r['direction'].capitalize()} is better. "
        f"Rows improved {x['improved']}, worsened {x['worsened']}, tied {x['tied']}.",
        "",
        "| Run | Mean | p50 | p95 | p99 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for side in ("baseline", "candidate"):
        row = q[side]
        lines.append(f"| {side.title()} | {r[side + '_mean']} | {row['p50']} | "
                     f"{row['p95']} | {row['p99']} |")
    lines.extend([
        "",
        f"Paired differences (candidate minus baseline) have mean **{r['delta']:+}** "
        f"and median **{exact['median_delta']}**. Each row has equal weight.",
        f"Exact totals across {c['matched']} rows are {exact['baseline_total']} "
        f"(baseline), {exact['candidate_total']} (candidate), "
        f"and {exact['delta_total']} (difference).",
        f"Relative change in means = {relative} ({r['zero_baselines']} zero baselines).",
    ])
    if r["groups"] is not None:
        lines.append(f"Retained groups = {r['groups']}.")
    test = r["sign_test"]
    if test:
        p = test["p_decimal"] or "undefined"
        lines.extend([
            "",
            f"Assumed independent units ({test['unit']}) = {r['independent_units']}.",
            f"Null hypothesis: {test['null']}.",
            f"Exact two-sided sign test on {test['target']}s, p = **{p}**. "
            f"Units improved {test['improved']}, worsened {test['worsened']}, "
            f"ties excluded {test['tied']}.",
        ])
    interval = r["bootstrap"]
    if interval:
        lines.append(f"95% percentile interval for the row-weighted mean delta = "
                     f"[{interval['low']}, {interval['high']}] "
                     f"({interval['repeats']} replicates, seed {interval['seed']}).")
    if r["gates"]:
        lines.extend(["", "## Observed-value gates", ""])
        for gate in r["gates"]:
            result = "PASS" if gate["passed"] else "FAIL"
            lines.append(f"- **{result}** `{gate['rule']}` = {gate['threshold']}")
    lines.extend(["", "## Interpretation", "", r["scope"], ""])
    lines.extend("- " + warning for warning in r["warnings"])
    return "\n".join(lines).rstrip()
