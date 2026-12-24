# Auditing Python changes

Use a trusted checkout. The tests run with host permissions, even when the verifier works on temporary copies. [Read the execution boundaries](../SECURITY.md#local-verification). Run `model-lens try --open` for a built-in example before pointing the tool at your project.

## Select a checkout, change and test

```sh
model-lens audit . --plan
model-lens audit . --base origin/main --plan
model-lens audit . --file billing.py:42 --test tests/test_billing.py::test_refund --open
model-lens audit . --deep --seconds 180 --limit 12 -o lens-runs/review
```

- Use the Git root. Pass paths relative to that root with forward slashes. Repeat `--file` and `--test` for additional files or nodes. Give a path to the Python executable with `--python` if dependencies aren't in the project's .venv. Install pytest 8.3 or 9 there. Use Python 3.11 or newer.
- The default scope compares working files including staged and untracked files with HEAD. A clean Python checkout falls back to the parent of the latest eligible non-merge Python change among the last 20 Python commits. The first commit and repositories without commits use whole files. Use `--file` for test-only diffs. Deletions have no current line to change.
- `--base REV` compares your current checkout to that revision, including any intervening changes. For a feature branch use the merge base with the integration branch. Fetch the needed commits before CI.
- Tests are matched by file and parent names, then references, then a small-suite fallback. Automatic selection takes at most four files. Inspect the plan. Discovery does not establish complete coverage. Override a poor selection with `--test`.
- Inputs are ordinary tracked and non-ignored untracked files. Virtual environments, common caches, build outputs, environment files, keys, symlinks and Git metadata are omitted. A snapshot is limited to 12,000 files and 128 MiB. Use UTF-8 source. A project needing a live checkout, external data or custom pytest plugins may require a smaller self-contained test.

## How it works

The verifier identifies possible changes using Python's syntax tree. It can drop simple field lookups, move comparison boundaries, flip booleans and swap selected arithmetic, comparison and logical operators. It prioritises field mappings and boundaries. A preview lists candidates before measuring reachability. An actual run selects from those reached by passing baseline tests, so the list can differ.

Each invocation gets a fresh copy, temporary home, reduced environment and the checkout and src directory on the import path. Pytest plugin autoload, cache and configured addopts are disabled. A bundled observer records test outcomes and which lines each test reached in the main thread. Code executed only in subprocesses, other threads or during collection can be missed. A line hit does not mean every expression on that line executed.

The default tries up to five changes in 90 seconds with 60 seconds per pytest run. Deep mode allows 25 changes, 600 seconds and up to three independent patch proposals. Budgets include control and proposal runs. File copying, cleanup and process shutdown can add time.

Model Lens reruns a focused group of passing tests against unchanged code when it differs from the baseline, then runs it against the modified copy. Only a test assertion with matching discovery and execution counts as a catch. Unexpected exceptions, timeouts, changed discovery, missing hits and skip changes are inconclusive. A test can be flaky. Reproduce surprising results before acting.

## Review and improve

A report directory contains report.html, audit.json and any independently verified test patches. Use a fresh folder on each run. Inspect a patch and confirm the expected value against the requirement. These checks demonstrate a difference in behaviour. They cannot establish which behaviour is correct.

- For simple numeric or boolean field mappings, the runner can propose an assertion based on values observed at the end of an unparameterised test function. This requires a matching local variable, dictionary or object field and a final assertion. The verifier also handles simple one-argument integer threshold predicates by testing the exact boundary.
- For more involved behaviour, write a new test in a file outside the checkout. Use a unique name such as test_refund_limit.py and pass `--extra-test path/to/test_refund_limit.py` with the same selection. The runner places it alongside the first selected test under a tests directory, preserving case and nested folders. Otherwise it uses the top-level tests directory in the temporary copy. Prefer a single focused function. The candidate must pass alongside the selected originals and independently, then fail by assertion on the altered code. Use `--no-patches` to disable proposals.
- Review each patch separately. Generated patches can overlap. Re-audit after applying one. With the example output folder above, use `git apply --check lens-runs/review/test-01.patch` before `git apply lens-runs/review/test-01.patch`. Run the full project suite afterwards.

## Evidence from earlier work

`model-lens history . --count 12` lists recent Python commits with a sample source file and any accompanying test filenames. Inspect an old fix, then target its current behaviour with `audit --file`. History selection does not replay past commits.

`model-lens evidence .` optionally reads the current Windows Codex command history format from CODEX_HOME or ~/.codex. It examines up to 300 recent commands mentioning pytest at the exact checkout root, and reports recognised summary counts, dates and shell exit codes. It flags a successful shell command that printed a failing summary. A script may intentionally test a failure or run multiple suites. Missing, truncated or redirected output cannot corroborate a claim. The command never executes recorded commands, reads chat messages or establishes the current state of the code. Other formats may be unsupported.

## Automation

Use `--json` for structured results. With `--ci` an audit exits 0 only if all supported candidates in scope were caught, 1 for findings needing review, and 2 for setup errors or incomplete coverage without findings. Review takes precedence over incomplete coverage. Without `--ci`, a completed report exits 0 even with findings or incomplete coverage. A blocked baseline or invalid input exits 2.

For a trusted CI job with test dependencies installed, run `model-lens audit . --base HEAD^ --ci --json`. Require a non-shallow checkout with the base available. Keep artifacts internal. The repository's original composite Action handles legacy evaluation bundles and does not run this audit.
