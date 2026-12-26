"""Optional conditional McNemar checks against SciPy and integer tail counts."""

import json
import math
import subprocess
import sys
import tempfile
from decimal import Decimal, localcontext
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Gains, losses, unchanged pairs. The largest case fits the 20,000-row CLI limit.
CASES = [
    (0, 0, 8), (1, 0, 2), (2, 0, 0), (5, 1, 0), (1, 5, 20), (5, 5, 0),
    (4, 5, 0), (13, 2, 3), (34, 0, 0), (90, 10, 0), (9998, 10002, 0),
    (1074, 0, 0), (1075, 0, 0), (0, 1075, 0), (1076, 0, 0), (20000, 0, 0),
]


def expected(gains, losses):
    """Count either the included tails or the smaller excluded middle."""
    n, k = gains + losses, min(gains, losses)
    denominator = 2**n
    if n - 2*k - 1 < k + 1:
        numerator = denominator - sum(math.comb(n, j) for j in range(k+1, n-k))
    else:
        numerator = 2 * sum(math.comb(n, j) for j in range(k+1))
    with localcontext() as ctx:
        ctx.prec = 17  # CLI display precision, applied only at division
        return Decimal(numerator) / Decimal(denominator)


def cli(folder, gains, losses, unchanged, grouped=False):
    pairs = [(0, 1)] * gains + [(1, 0)] * losses + [(0, 0)] * unchanged
    files = [folder / "base.csv", folder / "trial.csv"]
    for side, path in enumerate(files):
        with path.open("w", encoding="utf-8") as stream:
            print("id,metric,unit,value" + (",group" if grouped else ""), file=stream)
            for i, pair in enumerate(pairs):
                group = f",g{i//2}" if grouped else ""
                print(f"{i},solved,pass,{pair[side]}{group}", file=stream)
    cmd = [sys.executable, "-E", "-s", "-B", "-m", "paired_eval_stats", *files,
           "--kind", "binary", "--format", "json"]
    report = json.loads(subprocess.check_output(cmd, cwd=HERE.parent, timeout=30))
    assert report["table"] == dict(fail_pass=gains, pass_fail=losses,
                                   fail_fail=unchanged, pass_pass=0)
    return report


def main():
    if not __debug__:
        raise SystemExit("Run without -O so all checks execute.")
    pins = dict(line.split("==") for line in (HERE / "requirements.txt").read_text().splitlines())
    for pkg, pin in pins.items():
        try:
            installed = version(pkg)
        except PackageNotFoundError:
            installed = "missing"
        if installed != pin:
            raise SystemExit(f"Expected {pkg}=={pin}, found {installed}. "
                             "Install reference/requirements.txt in a separate venv.")
    from scipy.stats import binomtest

    errors, results = [], {}
    with tempfile.TemporaryDirectory() as tmp:
        for g, l, ties in CASES:
            test = cli(Path(tmp), g, l, ties)["mcnemar"]
            p = expected(g, l)
            assert test["discordant"] == g + l and Decimal(test["p_decimal"]) == p
            assert test["p_value"] == (float(p) or None)
            row = {"p_decimal": test["p_decimal"], "p_value": test["p_value"]}
            results[f"{g}/{l}/{ties}"] = row
            if g + l == 0:
                assert p == 1  # CLI convention, SciPy requires n >= 1
                row["case"] = "no_discordance"
                continue
            ref = float(binomtest(g, g+l, p=0.5, alternative="two-sided").pvalue)
            row["scipy"] = ref
            if float(p) < sys.float_info.min:
                # A tail can underflow before doubling. Keep these out of relative errors.
                assert math.isfinite(ref) and ref >= 0 and abs(ref - float(p)) <= math.ulp(0.0)
                row["case"] = "subnormal_or_underflow"
                continue
            assert math.isclose(float(p), ref, rel_tol=1e-12, abs_tol=0), (g, l, p, ref)
            errors.append(abs(float(p) - ref) / ref)
        grouped = cli(Path(tmp), 5, 1, 0, grouped=True)
        assert grouped["mcnemar"] is None
    assert len(errors) == 10 and len(results) == 16
    print(json.dumps({"python": sys.version.split()[0], "packages": pins,
                      "tool": grouped["tool_version"], "normal_checks": len(errors),
                      "max_relative_error": max(errors), "grouped_mcnemar": grouped["mcnemar"],
                      "gains/losses/unchanged": results}, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
