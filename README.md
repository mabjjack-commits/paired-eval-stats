# paired-eval-stats

[简体中文](README.zh-CN.md) · Python 3.9+ · MIT · No runtime dependencies

Compare two evaluation runs on the same tasks or sessions. The CLI checks pairing and units, reports how many outcomes changed in each direction, and distinguishes a sample difference from evidence about future runs. Everything runs locally. All examples are synthetic.

## Try it

For an offline trial, run these commands from the unpacked source root. All example paths below are relative to that directory. You can substitute `python3 -m paired_eval_stats` for the installed command.

```sh
python3 -m paired_eval_stats --version
python3 -m paired_eval_stats examples/base.csv examples/trial.jsonl --kind binary
```

To install the CLI, use a Python with setuptools ≥58 and wheel available for the first command. If you already have the wheel, place it in `dist/` under the source root and skip that command. These commands are for macOS or Linux. Runtime is offline.

```sh
python3 -m pip wheel --no-index --no-build-isolation --no-deps . -w dist
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --no-deps dist/paired_eval_stats-0.3.1-py3-none-any.whl
python -m pip check
paired-eval-stats --version
paired-eval-stats --help
```

Expect `paired-eval-stats 0.3.1`. If pip may download build tools, `python -m pip install .` in a fresh virtual environment is another option. The synthetic inputs below ship in the source distribution. The wheel installs just the tool.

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

## Continuous measurements

Use `--kind continuous` for nonnegative measurements such as latency or resource cost. Supply `--direction lower` for cost or `--direction higher` for a metric such as throughput. The input contract below applies, including explicit matching metric and unit, plain decimals from 0 through 10⁹ with up to nine fractional digits, and optional group IDs. Keep the workload, measurement window and units comparable. Negative changes remain allowed. For signed inputs use `--kind score`.

```sh
paired-eval-stats examples/tail-base.csv examples/tail-trial.jsonl --kind continuous --direction lower
paired-eval-stats examples/before.csv examples/after.csv --kind continuous --direction lower \
  --independent group --repeats 2000 --seed 42 --format json
```

### Reading the report

The six synthetic latencies in the first command have signed, ID-matched differences (candidate minus baseline) of 0, +15, −2, −10, −10 and +50 ms. Three rows improve, two worsen and one ties. The **median paired change is −1 ms**, although both runs have a median of 15 ms. Mean change is +43/6 ms and the candidate p95 rises to 82.5 ms from 47.5 ms. A single tail observation matters with only six pairs.

| JSON field | Meaning |
| --- | --- |
| `delta`, `median_delta` | Arithmetic mean and median of the paired differences. Even samples average the middle two. Every matched row gets equal weight. |
| `quantiles.baseline`, `quantiles.candidate` | Separate p50, p95, p99 as decimal strings. Sort each run's matched values and linearly interpolate at zero-based rank (n−1)q, using q = 0.50, 0.95, 0.99. |
| `relative_mean_change` | (sum of candidate − sum of baseline) / sum of baseline. A fraction, e.g. 43/125 = 0.344. Zero baseline mean yields null. Individual zero baselines stay in the sums and are counted in `zero_baselines`. No per-row division. |
| `changes` | Exact row counts for improved, worsened and tied under the specified direction, independent of any tolerance. |
| `sign_test`, `bootstrap` | Both null by default. No independence is inferred from filenames, IDs or the number of observations. |
| `exact` | Decimal strings for both totals, their difference and the median paired change. Divide `delta_total` by `coverage.matched` to audit the mean change or by nonzero `baseline_total` for the relative change. Numeric means, deltas, ratios and intervals use floats. Rounded values may look equal across a gate. |

### Two budget checks

**Latency.** Suppose the mean may increase by up to 8 ms while candidate p95 must stay at or below 80 ms. The two slowest candidate requests took 30 and 100 ms. Interpolation gives p95 = 30 + 0.75 × (100 − 30) = 82.5 ms. The mean passes but the tail fails, so the first command below exits 1. Investigate request q6 and collect comparable observations before drawing a service-wide conclusion from six requests.

**Network egress.** Suppose four jobs move from free local transfers to metered transfers. Every baseline cost is zero and the candidate total is USD 0.012. The mean increase is USD 0.003 per job. Relative change is undefined and appears as `null` in JSON. The second command checks an absolute mean budget of USD 0.003 and exits 0 at equality. Both scenarios are fictional. Run the commands separately.

```sh
paired-eval-stats examples/tail-base.csv examples/tail-trial.jsonl --kind continuous --direction lower --max-regression 8 --max-p95 80
paired-eval-stats examples/cost-base.csv examples/cost-trial.csv --kind continuous --direction lower --max-candidate 0.003 --format json
```

### Inference is optional

Only declare `--independent pair` for representative, independent paired IDs with no group column. For repeated observations within independent representative sessions, supply identical group assignments and use `--independent group`. A declaration inconsistent with the group column is rejected. If sessions overlap, measurements share time trends or independence is unknown, omit the flag. The program cannot validate the sampling design.

- This declaration requests an exact two-sided sign test. Each independent unit contributes one sign, based on its paired difference or its **within-group mean difference**. Drop zero signs for the test only. Given m non-ties, the null is independent, equally likely directions conditional on non-ties. Of 2^m equally likely sign patterns, exactly C(m,j) have j improvements. Sum the two inclusive tails as in the binary formula below. With no non-ties the p-value is undefined. Very few signs give limited resolution. `p_decimal` preserves tiny probabilities when `p_value` underflows to null. This test concerns direction among non-ties. It cannot establish a change in mean or tail latency.
- Add `--repeats B` to request a 95% percentile interval for **the row-weighted mean paired difference only**. This resamples whole pairs or whole groups, using each replicate's actual row count. It includes ties. `--seed` requires explicit repeats here. The same bootstrap limits below apply. Fewer than 10 independent units or exactly equal endpoints before rounding suppress the interval. With few or highly unequal groups, coverage may be poor. A sign test counts every group once, whereas a large group contributes more rows to the mean.
- Existing mean gates work on the observed data. With `lower`, `--max-p95 X` also requires candidate p95 ≤ X in raw units. Gate comparisons use scaled integers before any floating-point display rounding, including the fractional interpolation for p95. Gates require strict matching. A passing tolerance provides no statistical non-inferiority guarantee. Supply each option only once.

In the 16 synthetic sessions, 10 group means improve and 6 worsen, giving two-sided p = 0.454498291015625. Conditional on which units are non-tied, the null requires independent signs with improvement probability 1/2 **for each unit**. Balance in aggregate alone is insufficient. A single large slowdown can outweigh a majority of faster rows within one group. Tail counts use integers and `p_decimal` has up to 17 significant digits. The example's whole-group bootstrap interval of about [−7.81, −0.85] ms concerns the row-weighted mean change. The two statistics answer different questions and the interval is exploratory with 16 groups.

## Input contract

Pass **baseline first**, then candidate. Each file must be a regular UTF-8 `.csv` with a header or `.jsonl` with one object per line. Formats can differ. A leading BOM is accepted. Use exactly these fields, in any order.

| Field | Rules |
| --- | --- |
| `id` | Unique string identifying one paired observation. Case and leading zeros matter. |
| `metric` | Single metric label shared by both files, e.g. `solved` or `latency`. |
| `unit` | One shared unit. Use `pass` exclusively for binary outcomes. Use e.g. `ms`, `points`, `ratio` or `percent` for scores. |
| `value` | Binary requires exactly `0` or `1`. Scores use signed plain decimals such as `-0.125`. Continuous measurements must be nonnegative. JSON requires a number. |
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

### Repeated runs of one task

Twelve retries of one task can have twelve unique IDs and still represent just one task. If all twelve switch from fail to pass, omitting the group yields McNemar p = 0.00048828125 under the independent-pair assumption. That assumption cannot be inferred from the IDs. When tasks are the independent units, give these rows one shared task group on both sides. The table still counts twelve gains, but the tool withholds McNemar and has too few groups for an interval. The bootstrap seed only controls resampling. It cannot create new independent tasks. If tasks also share correlated runs or seeds across groups, a single grouping column may be inadequate. Read the result descriptively.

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
- `--seed` defaults to 0 (range 0–4294967295). For scores and grouped binary data, `--repeats` defaults to 2000 (1000–50000, at most 40 million unit draws). These options apply only to bootstrap analyses. IDs and group labels are sorted first. Pin the same tool and Python version for byte-for-byte reproducibility.
- Choose comparisons before seeing the outcomes. Repeated testing, checkpoint selection and many metrics can inflate false discoveries. No multiplicity adjustment or universal model ranking is provided.

## Reports and regression gates

Markdown is the default. For binary and score comparisons, `--format json` emits schema version 1 with coverage, means, delta, assumed independent units, table, inference, gates and warnings. Inapplicable or withheld analyses are `null`. Read `mcnemar.p_decimal` as a decimal string for extreme tails. Numeric `p_value` is null on underflow. Means and intervals are floating-point summaries. Exact scaled integer sums determine gates, whose thresholds are decimal strings.

```sh
paired-eval-stats examples/base.csv examples/trial.jsonl --kind binary \
  --min-candidate 0.70 --min-delta -0.01 --format json
paired-eval-stats examples/before.csv examples/after.csv --kind score \
  --max-candidate 150 --max-delta 0
```

`--min-candidate` and `--max-candidate` bound the observed candidate mean. `--min-delta` and `--max-delta` bound the signed paired difference. All are inclusive and must pass together. Binary thresholds are fractions in [0,1] for means or [−1,1] for changes. Score thresholds follow the score format, with delta bounds up to ±2×10⁹. Gates require strict matching and do not use p-values or intervals.

### Set a tolerance in the original units

Specify each option at most once. Repeated flags (including identical values or mixed `--flag value` and `--flag=value` spellings) fail with exit 2. An additional argument cannot silently weaken an earlier gate.

For binary and score data, supply `--direction` only with a regression margin. Continuous data always require a direction. Use `--direction` together with `--max-regression M` to allow an absolute worsening of at most M. The reported delta always remains candidate minus baseline. The regression margin checks observed means only. Passing does not establish statistical non-inferiority, equivalence, or likely future performance.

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

## Versions and replay

**0.3.1 corrects bootstrap endpoint rounding.** Each replicate mean stays a rational number through sorting and interpolation. Only the final endpoints are converted to floats. When distinct endpoints round to the same float, the report keeps the interval and warns that its nonzero width cannot be displayed. Check `warnings` before interpreting equal `low` and `high` values. The sampling sequence, observed-value gates and report schema are unchanged. Replaying earlier versions may produce different endpoints near a rounding boundary.

For a reproducible example, take 13 pairs ordered by IDs `00` through `12`. The first six decrease from 302.1 to 0 and the other seven increase from 0 to 685.9. With `--kind score --seed 4 --repeats 1000`, the lower endpoint interpolates between −74.1 and 1.9 at rank 24.975. The result is exactly 0. Version 0.3.0 reported about +2.27 × 10⁻¹⁶. The regression test also covers a sign reversal and both comparison directions. Exact arithmetic for these sampled values does not eliminate sampling uncertainty.

`tool_version` identifies the producing software. Decode reports by `kind` and `schema_version`. Version 0.3.0 retains schema 1 for binary and score reports and introduces a separate schema 1 for continuous reports. Older consumers should reject unknown kinds. Repeated analysis options, including previously overwritten flags such as `--seed`, now exit 2.

`tests/fixtures/` contains synthetic reports from 0.2.0 (commit `7396a1c`) for the first two installed examples with JSON output. Replay tests allow only `tool_version` to change. For byte-for-byte historical replay, retain the original inputs, options, Python version and tool version.

## Development

Run `python3 -m unittest discover -s tests -v`. Tests enumerate all fair sign patterns through 12 discordances, compare cluster sampling to explicitly expanded rows, and exercise the actual CLI. The GitHub Actions workflow also builds and installs a wheel on standard Linux runners.

[MIT license](LICENSE)
