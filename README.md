# paired-eval-stats

[简体中文](README.zh-CN.md) · Python 3.9+ · MIT · No runtime dependencies

Compare two evaluation runs on the same tasks or sessions. The CLI checks pairing and units, reports how many outcomes changed in each direction, and distinguishes a sample difference from evidence about future runs. Everything runs locally. All examples are synthetic.

## Try it

From an unpacked source tree, use `python3 -m paired_eval_stats` in place of the installed command for immediate offline use. To install a prebuilt wheel in a fresh environment, run the following from the directory containing the wheel.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --no-deps paired_eval_stats-0.2.0-py3-none-any.whl
paired-eval-stats --help
```

Alternatively, `python -m pip install .` builds from source and may fetch build tools. With setuptools ≥58 and wheel already installed, add `--no-index --no-build-isolation` to build offline. Example paths below are relative to the source tree.

```sh
paired-eval-stats examples/base.csv examples/trial.jsonl --kind binary
paired-eval-stats examples/before.csv examples/after.csv --kind score --seed 42 --format json
```

In the first example, pass rates move from **4/8 to 6/8**, a gain of **25 percentage points**. Three tasks switch to pass, one switches to fail. Only four pairs inform the conditional test, which gives **p = 0.625**. The small sample leaves substantial uncertainty.

| Baseline / candidate | Fail | Pass |
| --- | ---: | ---: |
| Fail | 1 | 3 |
| Pass | 1 | 3 |

The second example measures latency. The mean paired difference is **−4.3125 ms** across 32 rows in 16 sessions. The bootstrap draws sessions intact. The interval is exploratory with this few sessions.

## Input contract

Pass **baseline first**, then candidate. Each file must be a regular UTF-8 `.csv` with a header or `.jsonl` with one object per line. Formats can differ. A leading BOM is accepted. Use exactly these fields, in any order.

| Field | Rules |
| --- | --- |
| `id` | Unique string identifying one paired observation. Case and leading zeros matter. |
| `metric` | Single metric label shared by both files, e.g. `solved` or `latency`. |
| `unit` | One shared unit. Use `pass` exclusively for binary outcomes. Use e.g. `ms`, `points`, `ratio` or `percent` for scores. |
| `value` | Binary requires exactly `0` or `1`. Scores use signed plain decimals such as `-0.125`. JSON requires a number. |
| `group` | Optional string for an independent block, e.g. session ID. Supply it on every row of both files or nowhere. Each matched ID must have the same group on both sides. |

```csv
id,metric,unit,value,group
s1-01,latency,ms,120.5,s1
s1-02,latency,ms,98,s1
```

```jsonl
{"id":"s1-02","metric":"latency","unit":"ms","value":100,"group":"s1"}
{"id":"s1-01","metric":"latency","unit":"ms","value":116,"group":"s1"}
```

- Labels contain 1–128 Unicode alphanumerics or `._-:/`. Matching is literal, with no trimming, case folding, or Unicode normalization.
- Scores have absolute value ≤ 10⁹ and up to nine fractional digits. Use ASCII digits, optional minus, no leading zeros except the single integer zero, no exponent. Booleans, nulls, nonfinite numbers, quoted JSON values, extra fields, duplicate keys/headers, blank lines and multiline records fail validation.
- Different metrics, units and group schemas are errors, even on unmatched rows. Unit labels are declarations. Check that both runs use identical grading rules, denominators and scales before exporting. No automatic conversion or guessing.
- Each file allows 1–20,000 data rows, ≤16 MiB, ≤8,192 bytes per physical line including line endings. Duplicate IDs always fail. By default ID sets must match. `--missing drop` explicitly takes the nonempty intersection, reports counts on each side and warns about selection bias. Never silently count a missing observation as failure. Dropping a timed-out candidate may favor it. Predefine how to score timeouts and failed runs.
- For one measurement per independent session, use the session as `id`. For multiple observations per session, give each observation a unique ID and share the session as `group`. Missing rows are dropped individually under `drop`, so a group can be partially observed.

## What is estimated

For matched IDs, define `dᵢ = candidateᵢ − baselineᵢ`. The reported delta is `sum(dᵢ)/N`, giving each row equal weight. Positive changes increase the metric, which can be undesirable for latency. For binary data the change is a fraction, so `0.01` means one percentage point. Grouping changes inference, never the observed weighting. If each session should have equal weight, aggregate to one score per session before comparison.

**Binary, independent pairs.** Table keys are baseline then candidate. Let `g = fail_pass`, `l = pass_fail`, `m = g+l`. The rate change is `(g-l)/N`. Under the null of equally likely discordance directions for independent, exchangeable pairs, condition on discordance. Each of the `2^m` sign patterns then has equal probability, and `C(m,j)` patterns have exactly `j` gains. Symmetry yields the inclusive two-sided exact McNemar tail

```text
p = min(1, 2 * sum(C(m,j), j=0..min(g,l)) / 2^m)
```

With no discordance the convention is p = 1. With all m > 0 changes in one direction, p = 2^(1−m). Integer counts avoid a normal approximation. The final decimal is rounded to 17 significant digits. A large p cannot demonstrate equivalence. With `group`, the table remains available and a cluster bootstrap replaces the independent-pair test.

**Scores and grouped binary data.** The 95% percentile bootstrap samples N pairs with replacement or, for G groups, G whole groups with replacement. Each replicate divides its summed differences by its resampled row count, including repeated groups. This targets the row-weighted effect (population ratio of expected group sum to expected group size). It is not an average of session means. Quantiles use linear interpolation at zero-based ranks `(B−1) × {0.025, 0.975}`.

- Use independent, representative pairs or independent, representative groups with arbitrary within-group dependence. This cannot account for cross-group dependence, overlapping blocks, systematic grading changes, or run-to-run randomness absent from the inputs. For a fixed benchmark without a sampling model, read the summaries descriptively.
- Fewer than 10 sampling units suppresses the interval. Below 30 units, a dominant group (>25% of rows), or a collapsed interval triggers a warning. These are practical flags, not coverage guarantees. A constant observed difference can hide unseen variation. Additional resamples cannot substitute for additional independent observations.
- The group share uses matched rows only. A group above 25% triggers a warning even if the interval is withheld. Exactly 25% does not.
- `--seed` defaults to 0 (range 0–4294967295). `--repeats` defaults to 2000 (1000–50000, at most 40 million unit draws). These options apply only to bootstrap analyses. IDs and group labels are sorted first. Pin the same tool and Python version for byte-for-byte reproducibility.
- Choose comparisons before seeing the outcomes. Repeated testing, checkpoint selection and many metrics can inflate false discoveries. No multiplicity adjustment or universal model ranking is provided.

## Reports and regression gates

Markdown is the default. `--format json` emits schema version 1 with coverage, means, delta, assumed independent units, table, inference, gates and warnings. Inapplicable or withheld analyses are `null`. Read `mcnemar.p_decimal` as a decimal string for extreme tails. Numeric `p_value` is null on underflow. Means and intervals are floating-point summaries. Exact scaled integer sums determine gates, whose thresholds are decimal strings.

```sh
paired-eval-stats examples/base.csv examples/trial.jsonl --kind binary \
  --min-candidate 0.70 --min-delta -0.01 --format json
paired-eval-stats examples/before.csv examples/after.csv --kind score \
  --max-candidate 150 --max-delta 0
```

`--min-candidate` and `--max-candidate` bound the observed candidate mean. `--min-delta` and `--max-delta` bound the signed paired difference. All are inclusive and must pass together. Binary thresholds are fractions in [0,1] for means or [−1,1] for changes. Score thresholds follow the score format, with delta bounds up to ±2×10⁹. Gates require strict matching and do not use p-values or intervals.

### Set a tolerance in the original units

Specify each gate at most once. Repeated flags (including identical values or mixed `--flag value` and `--flag=value` spellings) fail with exit 2. An additional argument cannot silently weaken an earlier gate.

Use `--direction` together with `--max-regression M` to allow an absolute worsening of at most M. The reported delta always remains candidate minus baseline. This policy checks observed means only. Passing does not establish statistical non-inferiority, equivalence, or likely future performance.

| Preferred direction | Inclusive condition | Equivalent raw gate | Example |
| --- | --- | --- | --- |
| `higher` | delta ≥ −M | `--min-delta -M` | A pass-rate drop of 1 percentage point uses M = 0.01 |
| `lower` | delta ≤ M | `--max-delta M` | An increase of 5 ms uses M = 5 |

Use a nonnegative M in the same decimal format as a delta bound. Binary pass rates require `higher` and M ≤ 1. Do not mix this pair of flags with explicit delta bounds. Candidate bounds can be added independently. JSON includes the requested `regression_policy` only when supplied, plus the equivalent signed rule in `gates`.

```sh
paired-eval-stats examples/base.csv examples/trial.jsonl --kind binary --direction higher --max-regression 0.01
paired-eval-stats examples/before.csv examples/after.csv --kind score --direction lower --max-regression 5 --max-candidate 150
```

| Exit | Meaning |
| --- | --- |
| 0 | Valid report, all requested gates pass or none requested |
| 1 | Valid report, at least one gate fails |
| 2 | Invalid arguments, input or computation budget. Diagnostic on stderr |

## Development

Run `python3 -m unittest discover -s tests -v`. Tests enumerate all fair sign patterns through 12 discordances, compare cluster sampling to explicitly expanded rows, and exercise the actual CLI. The GitHub Actions workflow also builds and installs a wheel on standard Linux runners.

[MIT license](LICENSE)
