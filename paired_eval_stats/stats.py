"""Inference on paired observations. All effects are candidate minus baseline."""

import random
from decimal import Decimal, localcontext
from fractions import Fraction

from . import __version__
from .data import InputError, SCALE, match

MIN_UNITS = 10
MAX_DRAWS = 40_000_000


def exact_mcnemar(gains, losses):
    """Conditional test on discordant binary pairs."""
    return _two_sided_binomial(gains, losses)


def _two_sided_binomial(gains, losses):
    """Two-sided conditional binomial tail including the observed outcome."""
    n = gains + losses
    k = min(gains, losses)
    if 2 * k >= n - 1:
        return Decimal(1)
    # C(n,i) = C(n,i-1) * (n-i+1) / i. Round only at final division.
    term = total = 1
    for i in range(1, k + 1):
        term = term * (n - i + 1) // i
        total += term
    with localcontext() as ctx:
        ctx.prec = 17
        return Decimal(2 * total) / Decimal(1 << n)


def _blocks(pairs, grouped):
    if not grouped:
        return [(b.value - a.value, 1) for a, b in pairs]
    sums = {}
    for a, b in pairs:
        value, count = sums.get(a.group, (0, 0))
        sums[a.group] = (value + b.value - a.value, count + 1)
    return [sums[group] for group in sorted(sums)]


def _percentile(ordered, per_mille):
    # Linear interpolation on zero-based rank (B-1)*q.
    index, rest = divmod((len(ordered) - 1) * per_mille, 1000)
    if rest == 0 or ordered[index] == ordered[index + 1]:
        return ordered[index]
    return (ordered[index] * (1000 - rest) + ordered[index + 1] * rest) / 1000


def bootstrap(blocks, repeats, seed, warnings, *, withhold_degenerate=False):
    units = len(blocks)
    if units < MIN_UNITS:
        warnings.append("Fewer than 10 independent units. Bootstrap interval withheld.")
        return None
    if units * repeats > MAX_DRAWS:
        raise InputError("bootstrap exceeds 40000000 draws. Reduce --repeats.")
    if units < 30:
        warnings.append("Fewer than 30 units. Percentile coverage may be poor.")
    choose = random.Random(seed).choice
    means = []
    for _ in range(repeats):
        total = count = 0
        for _ in range(units):
            diff, size = choose(blocks)
            total += diff
            count += size
        # Unequal groups can give every draw a different denominator.
        # Rounding before interpolation can even reverse an endpoint's sign.
        means.append(Fraction(total, count * SCALE))
    means.sort()
    exact_low, exact_high = _percentile(means, 25), _percentile(means, 975)
    low, high = float(exact_low), float(exact_high)
    if exact_low == exact_high:
        warnings.append("Collapsed interval. Resampling cannot reveal unseen variation.")
        if withhold_degenerate:
            warnings.append("Degenerate bootstrap interval withheld.")
            return None
    elif low == high:
        warnings.append("Distinct bootstrap endpoints round to the same float. "
                        "The displayed interval cannot show its nonzero width.")
    return {
        "method": "percentile",
        "confidence": 0.95,
        "low": low,
        "high": high,
        "repeats": repeats,
        "seed": seed,
    }


def _table(pairs):
    cells = {"fail_fail": 0, "fail_pass": 0, "pass_fail": 0, "pass_pass": 0}
    for a, b in pairs:
        left = "pass" if a.value else "fail"
        right = "pass" if b.value else "fail"
        cells[f"{left}_{right}"] += 1
    return cells


def _gates(limits, candidate_sum, delta_sum, count):
    gates = []
    for name, limit in sorted(limits.items()):
        bound, target = name.split("_")
        total = candidate_sum if target == "candidate" else delta_sum
        passed = total >= limit * count if bound == "min" else total <= limit * count
        threshold = format((Decimal(limit) / SCALE).normalize(), "f")
        gates.append({"rule": name, "threshold": threshold, "passed": passed})
    return gates


def compare(a, b, kind, missing, repeats, seed, limits):
    pairs, coverage = match(a, b, missing)
    blocks = _blocks(pairs, a.grouped)
    n = len(pairs)
    left = sum(x.value for x, _ in pairs)
    right = sum(y.value for _, y in pairs)
    warnings = []
    if coverage["baseline_only"] or coverage["candidate_only"]:
        warnings.append("Unmatched IDs excluded. Selective missingness may bias the result.")
    # Concentration is a property of the matched sample, even without an interval.
    if a.grouped and 4 * max(size for _, size in blocks) > n:
        warnings.append("One group contains over 25% of rows. Check its influence.")
    if len(blocks) < MIN_UNITS:
        warnings.append("Very few independent units. Treat the observed change as exploratory.")
    report = {
        "schema_version": 1,
        "tool_version": __version__,
        "kind": kind,
        "metric": a.metric,
        "unit": a.unit,
        "coverage": coverage,
        "independence_unit": "group" if a.grouped else "pair",
        "independent_units": len(blocks),
        "estimand": "row-weighted mean of candidate minus baseline on matched IDs",
        "baseline_mean": left / (n * SCALE),
        "candidate_mean": right / (n * SCALE),
        "delta": (right - left) / (n * SCALE),
        "table": None,
        "mcnemar": None,
        "bootstrap": None,
        "gates": _gates(limits, right, right - left, n),
        "warnings": warnings,
        "scope": (
            "Inference assumes independent, representative sampling units. "
            "This comparison cannot establish general superiority."
        ),
    }
    if left != right and report["baseline_mean"] == report["candidate_mean"]:
        warnings.append("Rounded means coincide. Delta and gates use the original scaled integers.")
    if kind == "binary":
        table = _table(pairs)
        report["table"] = table
        gains, losses = table["fail_pass"], table["pass_fail"]
        if a.grouped:
            warnings.append("Grouped observations. Independent-pair McNemar test withheld.")
        else:
            p = exact_mcnemar(gains, losses)
            report["mcnemar"] = {
                "discordant": gains + losses,
                "p_value": float(p) or None,
                "p_decimal": str(p),
                "alternative": "two-sided",
            }
            if gains + losses == 0:
                warnings.append("No discordant pairs. p = 1 by convention, not evidence of equivalence.")
            elif gains + losses < 10:
                warnings.append("Few discordant pairs. The exact test has limited resolution.")
    if kind == "score" or a.grouped:
        report["bootstrap"] = bootstrap(blocks, repeats, seed, warnings)
    return report
