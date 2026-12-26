# Optional comparison with SciPy 1.17.0

[简体中文](README.zh-CN.md) · [Recorded run](result.json) · [Pinned packages](requirements.txt)

The recorded run used paired-eval-stats 0.3.0 at [`d4932fd`](https://github.com/mabjjack-commits/paired-eval-stats/tree/d4932fd00e8dee649d871e1b72f534f3e87d7bed) with CPython 3.12.15 on macOS 26.6.2 arm64. The script runs `python -m paired_eval_stats` from the current checkout against temporary synthetic CSV files. It never contacts an external service.

## Reproduce from the repository root

Use a fresh checkout and a dedicated CPython 3.12 environment. The scientific stack requires Python ≥3.11. These instructions target a system with matching PyPI wheels (macOS 14+ arm64 for the tested wheels). Other platforms and interpreters are unverified. Only installation needs the network. Use an empty environment separate from normal development.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: -r reference/requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -I reference/check.py
```

Success prints JSON and exits 0. A failed check or missing dependency exits nonzero. Numeric tolerances apply across builds, so compare the measurements rather than requiring identical output bytes. The check lives only in the repository. It adds no runtime dependency and leaves `python3 -m unittest discover -s tests` unchanged.

## What the check covers

For independent binary pairs let g count gains (0→1), l losses (1→0) and m = g+l. The null makes each discordant direction equally likely. Conditional on m > 0, compare with [binomtest](https://docs.scipy.org/doc/scipy-1.17.0/reference/generated/scipy.stats.binomtest.html) using `k=g, n=m, p=0.5, alternative="two-sided"`. Only at this symmetric null does the comparison here use twice the smaller inclusive tail, capped at 1. Unchanged pairs do not enter m.

The [script](check.py) independently counts outcomes with `math.comb`, subtracting the middle from 2ᵐ when cheaper. It checks all 16 ungrouped `p_decimal` values against integer counts rounded at the final division to 17 significant digits. Result keys give gains/losses/unchanged. For 10 normal-range results the maximum relative difference from SciPy was 1.69 × 10⁻¹⁵ (tolerance 10⁻¹², absolute tolerance 0). Reversing 5/1 and adding 20 unchanged pairs preserves p = 0.21875.

### Floating-point limits

Five subnormal or underflow cases are checked separately within one binary64 minimum positive step of the rounded result. The integer check still applies. With all m changes in one direction the mathematical p is 2¹⁻ᵐ. The recorded run gave:

| m | SciPy | CLI p_value | CLI p_decimal |
| ---: | ---: | ---: | ---: |
| 1075 | 0.0 | 5e-324 | 4.9406564584124654E-324 |
| 1076 | 0.0 | null | 2.4703282292062327E-324 |
| 20000 | 0.0 | null | 5.0247761153974892E-6021 |

A tail can round to zero before doubling. At m = 1075 the two-sided value is 2⁻¹⁰⁷⁴. Read the decimal string with a decimal parser for extreme tails. A displayed zero does not imply an impossible event.

With m = 0 the CLI uses p = 1 by convention and SciPy requires positive n. For grouped pairs the CLI withholds independent McNemar inference. Neither case enters the relative error. No comparison is made for bootstrap intervals, continuous outcomes or practical effects.
