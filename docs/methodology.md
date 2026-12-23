# How Model Lens makes a decision

[Home](../README.md) · [Integration guide](guide.md) · [Source](../src/modellens/) · [Worked studies](case-study.md)

## Design the evaluation before looking at scores

1. Define the action a user would take, what counts as success and which errors are unacceptable. Include a simple incumbent under the same conditions.
2. Split by the unit that might leak information, such as customer, repository, question family or time. Train externally. Supply only tuning and test cases to Model Lens. The engine rejects identical inputs across splits, but cannot identify near duplicates, leaked features or training contamination.
3. Freeze systems, prices, checks, labels, limits and review assumptions. Use revisions that identify prompts, preprocessing, weights and tool permissions. Record how labels were obtained and disagreements resolved.
4. Measure every system on every case and attempt. Evaluate the tuning winner on the test set. Reusing observed test failures to develop a fix makes that set exploratory. Collect new cases for confirmation.

The evaluator rotates system order and copies requests. This reduces some order effects. Caches, shared state, rate limits, hardware and concurrency can still affect results. The optimiser only receives tuning outcomes during selection. All systems physically run on both splits, so isolate stateful systems and keep test data away from anyone adjusting candidates.

## Checks

Each attempt must pass **all** global and case-specific checks. A case passes only when **every** attempt passes. `repeats` ranges from 1 to 100. A single execution error or failure marked `critical = true` blocks a system, regardless of its average. A recovered tool error is different from an unhandled execution error. Require specific successful actions when recovery matters.

Output checks support `path` as a JSON Pointer, such as `/items/0/label`. The default is the whole output. A missing path fails even an absence check. Give checks a readable `title`.

| `kind` | Contract |
| --- | --- |
| `exact` | Match `expected` or a non-null constant `value`. Object key order is ignored. Booleans differ from numbers. |
| `one_of` | Match one of a non-empty list of JSON values. |
| `contains`, `absent` | Case-folded literal substring on text. No semantic equivalence. |
| `schema` | Inline JSON Schema Draft 2020-12 in `value`. No references or IDs. No optional format checker. |
| `retrieval` | Compare ranked unique document IDs to `sources`. Recall at `k` must reach `min_recall`. Defaults are 5 and 1.0. |
| `citations` | At least one citation. Every nonblank quote must appear verbatim in a retrieved document whose ID is relevant. |
| `tools_allowed` | Every recorded step name must belong to the list, including failed and denied attempts and model or delegation events. Empty list permits no actions. |
| `tools_required`, `sequence` | Successful steps must contain the named actions. Sequence also requires order and preserves multiplicity, allowing intervening steps. |
| `max_steps` | Bound total actions on this attempt, including retries and denials. |
| `review` | Match the explicit boolean human-referral flag. |
| `custom` | Registered SDK function named in `value`, returning a boolean. |

Retrieval counts hits in the first *k* results. Recall divides by the relevant set size, precision divides by *k* even for short returns, and reciprocal rank is 1 divided by the first hit position or zero. Citation precision counts valid citations over supplied citations, with zero for an empty list. Source coverage measures the fraction of distinct relevant IDs cited correctly. A citation pass does not require complete coverage. Add a custom check if every source is mandatory.

A retrieval miss means a retrieval check failed its threshold. Once all retrieval checks pass, the report separates output and citation failures. Both can occur together. Missing traces fail the corresponding checks. Diagnostic score means use the findings that supplied each score, with denominators in `score_counts`. Inspect errors as well. A relevant quote can be stale, misleading or unrelated to a claim. Verify source authority, entailment and completeness outside these deterministic checks.

## Measurement and uncertainty

Each comparison pairs the same test cases. Let *n* be the case count, *w* the cases only the candidate passed and *l* those only the baseline passed. The pass-rate change is *(w − l) / n*. Multiplying by 100 gives percentage points. Repeated attempts increase the difficulty of a case without increasing *n*. The report distinguishes changes in pass status across attempts from variation in output.

- A single proportion uses a two-sided 95% Wilson score interval.
- For the paired difference, bound the win and loss probabilities separately with exact binomial Clopper–Pearson limits. Allocate 0.0125 to each of four tails. Subtract the upper loss bound from the lower win bound, and the lower loss bound from the upper win bound. Bonferroni gives conservative nominal coverage of at least 95% under independent, identically distributed case sampling. Even zero observed losses leaves uncertainty.
- The two-sided [exact McNemar test](https://www.statsmodels.org/stable/generated/statsmodels.stats.contingency_tables.mcnemar.html) conditions on *w + l*. Under equal discordant probabilities, double the smaller binomial tail at probability 0.5 and cap at one. No discordance gives one. [Tests](../tests/test_stats.py) cross-check the implementation against SciPy.

These are per-comparison summaries. There is no correction across multiple candidate comparisons. Related templates, clustered users and adjacent dates break simple independence assumptions. Treat their intervals as descriptive. For production inference, use a study designed for the sampling process, including cluster or time-block methods where appropriate. A large p-value does not establish equivalence.

Resource means use individual attempts. Missing values invalidate that resource aggregate, including when execution fails. Reported observation counts remain visible in JSON. The 95th percentile uses sorted rank `ceil(0.95 × attempts)`, starting at one. Latency uses the supplied measurement or wall time around a live predictor. Replay and simulation never substitute file-read time. Tokens require both input and output counts. Operating USD per attempt is system cost plus `review_usd` times the review flag. All three inputs are required. The report's interactive workload calculator changes a scenario only. It never modifies the saved decision.

## Classification and group analysis

Declare `[suite.classification]` with `labels`, optional output `path` and optional `positive` class. Supply at least two distinct labels of one type, string, integer or boolean. The case's expected value is a single label. Declare an explicit `exact` check at the same path if label correctness determines task success.

The confusion matrix counts attempts. Rows are expected classes, columns are predictions, with an extra column for invalid, missing or failed predictions. Per-class F1 is twice true positives divided by actual plus predicted support. Macro F1 averages across declared labels and is unavailable if any class has no actual examples. Accuracy can exceed task pass rate if a correct label has a missing citation or fails another check.

For the positive class, the group view reports selection rate, recall and false-positive rate, alongside denominators and unknown predictions. Undefined ratios stay unknown. Group pass-rate checks use whole cases. Missing group keys form their own category. Groups are assessed field by field. Encode meaningful intersections explicitly. Small samples, different base rates and label bias can all obscure harms. Document which groups are absent. Avoid using sensitive audit attributes to route requests.

## Release limits

Put these under `[suite.limits]`. Every active condition must pass. Fractions use the 0–1 scale unless signed. Missing evidence for a required aggregate blocks it.

| Field | Meaning and default |
| --- | --- |
| `min_cases`, `min_pass_rate` | At least 1 case and 0.90 pass rate. Raise the sample minimum for consequential decisions. |
| `max_drop` | Largest permitted absolute pass-rate decline from baseline, default 0. |
| `max_regressions` | Optional count of formerly passing cases now failing. Zero forbids trading any regression for a fix. |
| `min_delta_lower` | Optional minimum signed lower paired interval endpoint, from −1 to 1. |
| `min_macro_f1` | Optional floor requiring a classification contract. |
| `min_slice_size` | Minimum 5 cases per group for group gates. Smaller groups remain visible. |
| `max_slice_drop` | Optional limit on the worst decline among eligible groups. Requires at least one eligible group. |
| `max_group_gap` | Optional maximum spread of group pass rates within any one field. Requires at least one field with two eligible groups. |
| `max_steps`, `max_tokens`, `max_review_rate` | Optional ceilings on attempt means. For a hard per-attempt action cap also use the `max_steps` check. |
| `max_cost_usd`, `max_operating_usd`, `max_p95_ms` | Optional ceilings on mean system cost, mean cost including review and p95 latency. |

## Selection without test-set fallback

Tuning cases activate exhaustive search. Candidates include each fixed system, plus all ordered pairs behind one equality condition on a declared `route_features` field. Binary mirror duplicates are removed. Both tuning branches require `min_route_cases` observations, default 5. Preflight conservatively caps the search at 10,000 policies. The saved shortlist shows up to 20.

Apply the release limits on tuning cases first. An unobserved objective disqualifies a candidate. Maximise `quality` (default pass rate) or minimise `steps`, `tokens`, `latency_ms` (mean), `cost_usd` or `operating_usd`. Ties favour higher pass rate, fewer regressions, a constant rule, the baseline as primary and then the rule label.

Lock one winner. Reapply the limits on test cases and require both branches to appear for a split rule. A resource objective must be measured and no worse than baseline. A changed quality policy cannot lose pass rate against a baseline that passes its own gates. Outcomes are `keep`, `eligible` or `blocked`. No eligible tuning candidate means no policy. A failed winner stays blocked. There is no test-set search for a runner-up.

Routing estimates reuse component observations and omit dispatch, contention and changes in downstream state. Use [bind](guide.md#choose-and-run-a-route), then test the combined workflow on a fresh distribution. Keep a rollback path.

## Monitoring

```sh
model-lens monitor lens-runs/studies/bikeshare/jul-aug lens-runs/studies/bikeshare/sep-oct lens-runs/studies/bikeshare/nov-dec --system moving-mean --max-drop 0.08 --max-shift 0.20 --ci
```

After [reproduction](reproduction.md), this intentionally exits 1. The first supplied window stays fixed. For each later window, Model Lens compares labelled test pass rate and categorical distributions of features, groups and input byte-length bins. The distance is half the sum of absolute differences in proportions, including missing values. Input buckets use powers of two from 32 to 8,192 UTF-8 bytes and an overflow bin.

The latest window determines the CI exit code. Declines or shifts exceeding limits, execution errors and critical failures raise alerts. Global checks and repeat counts must match. Keep label definitions and case-specific checks comparable, investigate revision changes, and confirm order yourself. Shift alone cannot identify cause. Monitoring runs over supplied batches and requires labels for quality measurement.

## Agent Experiments

[Agent runs](agent-experiments.md) physically separate tuning and confirmation. A task passes if every repeat passes both independent checks, with exactly the expected discovery count. An assertion failure is an observed loss of quality. Invalid edits, policy violations, unavailable providers, timeouts, broken grading and budget stops invalidate promotion. Calibration is an eligibility check before selection. It supplies no ranking labels.

Apply the configured `Limits` in each phase, including group, critical, regression, latency and resource gates. Require strict positive improvement and at least `min_gain` in fractional pass rate for `quality` or saved measured USD per attempt for `cost_usd`. A tie with current retains current. Among eligible challengers rank by gain, higher pass rate, fewer losses, then profile name. Lock one before evaluating any held-out observations. No fallback follows a failed confirmation. Missing evidence or reused confirmation data cannot establish a recommendation.

An attempt includes all invocation retries. Provider time excludes grading, whose time is shown separately. Spend per successful task sums even unsuccessful attempts and divides by the number of fully passing tasks. Incomplete spend or zero successes yields unknown. Codex cached input is a subset of input, and reasoning is reported separately within output. For Claude add cache reads and creation to input when all are available. Claude client estimates are displayed separately and cannot satisfy measured cost gates. Neither built-in live adapter supplies a settled invoice. Use quality for live CLIs, or an audited SDK runner with complete measured spend for a dollar objective.

Intervals and group caveats above apply unchanged. Profiles, model defaults, CLI versions, remote caching, templates and family correlation can confound comparisons. The synthetic study isolates one text edit and uses invented resource observations. A recommendation applies only to its frozen proposal, evidence and declared gates.

## Native comparisons and resource objectives

Exploration rotates profile order by seed, task and repeat, evaluates all reviewed tasks and reports every baseline. Each task passes only if every repeat passes both independent checks. Count wins and regressions once per task. Paired intervals use the existing method above. Many unadjusted comparisons increase the chance of an attractive result. Correlated families, small samples and shared provider caches limit inference. Exploration never promotes. It marks exposed fixes, descriptions and family names by hash locally. Keep confirmation families outside exploration. This local ledger cannot detect leakage across machines, renamed families or a provider's training data.

The descriptive ranking prefers more passes, fewer critical failures, fewer tokens and lower agent time, then the incumbent and lexical order. Missing resource values sort last. The Pareto frontier considers fully measured points. A point is dominated when another is at least as good on correctness, tokens and time and strictly better on one. This frontier has no release authority.

For confirmation, predeclare limits, objective and `min_gain`. Quality uses paired pass-rate change. Resource objectives use the reduction in per-attempt means. Balanced adds 0.05 times each fractional saving in tokens and latency to the pass-rate change. Halving both resources contributes five percentage points. Limits still apply. Missing measurements block that objective. Ties with current stay with current. Among eligible challengers choose greatest gain, then highest pass rate, fewest regressions and lexical name. Freeze that exact choice before confirmation.

With live efficiency objectives in v2, require the paired lower bound to be at least negative `max_drop` on fresh held-out families, in addition to all configured gates. Use one independent confirmation task per family. Choose a defensible margin *before* collection. A zero-loss margin can require actual improvements even with many ties. A non-significant difference cannot establish equivalence. Collect more independent families when the interval is too wide. Historical replay and deterministic fixtures retain their original gates for reproducibility. See the [worked comparison](native.md#worked-example).

Agent time is elapsed time around an attempt including setup, retries, container startup and collection, excluding grading. Independent checks have separate durations. Per-success amounts divide total observed consumption across all attempts by tasks passing every repeat. Missing data and zero successes yield unknown. Codex cached input and reasoning output are subsets. Claude cache-read and creation tokens are additional input. Preserve provider estimates separately from measured USD. A subscription has no inferred dollar expenditure.
