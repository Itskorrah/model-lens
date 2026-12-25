# Auditing Python, JavaScript and TypeScript changes

Use a trusted checkout. The tests run with host permissions, even when the verifier works on temporary copies. [Read the execution boundaries](../SECURITY.md#local-verification). Run `model-lens try --open` for a built-in example before pointing the tool at your project.

## Select a checkout, change and test

```sh
model-lens audit . --plan
model-lens audit . --base origin/main --plan
model-lens audit . --file billing.py:42 --test tests/test_billing.py::test_refund --open
model-lens audit . --deep --seconds 180 --limit 12 -o lens-runs/review
```

- Use the Git root. Pass paths relative to that root with forward slashes. Repeat `--file` and `--test` for additional files or nodes. Give a path to the Python executable with `--python` if dependencies aren't in the project's .venv. Install pytest 8.3 or 9 there. Use Python 3.11 or newer.
- The default scope compares working files including staged and untracked files with HEAD. A clean checkout falls back to the parent of the latest eligible non-merge source change among the last 20 supported commits. The first commit and repositories without commits use whole files. Use `--file` for test-only diffs. Deletions have no current line to change.
- `--base REV` compares your current checkout to that revision, including any intervening changes. For a feature branch use the merge base with the integration branch. Fetch the needed commits before CI.
- Tests are matched by file and parent names, then references, then a small-suite fallback. Automatic selection takes at most four files. Inspect the plan. Discovery does not establish complete coverage. Override a poor selection with `--test`.
- Inputs are ordinary tracked and non-ignored untracked files. Virtual environments, common caches, build outputs, environment files, keys, symlinks and Git metadata are omitted. A snapshot is limited to 12,000 files and 128 MiB. Use UTF-8 source. A project needing a live checkout, external data or custom pytest plugins may require a smaller self-contained test.

## JavaScript and TypeScript

Use Node 24+ and self-contained `node:test` files. Choose a binary with `--node PATH` if needed. Start with the TypeScript example or point the verifier at a real Git root.

```sh
model-lens try --engine node --open
model-lens audit . --engine node --plan
model-lens audit . --test "tests/*.test.mjs" --seconds 240 --plan
model-lens audit . --file src/score.ts:12 --test tests/score.test.ts --open
model-lens audit . --file src/score.ts:12 --test tests/score.test.ts --append-test ../edge.ts
```

The parser accepts .js, .mjs, .cjs, .ts, .mts and .cts source. Node must be able to load every selected file directly. Use explicit runtime import extensions and erasable TypeScript. No type checking, transpiler, path alias resolution, Jest, Vitest or JSX is provided. The snapshot excludes node_modules. The tool never installs packages or invokes package scripts. Use a smaller self-contained suite if imports fail. In a mixed diff choose `--engine node` or `--engine python` to run each separately.

Model Lens looks for `node:test` imports, changed test files, references to the target and matching names. A quoted --test pattern matches test filenames within a single directory. Preview larger selections first. For each change it reruns the entire selected group with built-in coverage. A line hit is approximate. Multiple expressions and unexecuted branches can share a line. A catch requires a Node assertion in a selected file, matching test names and stable skips. Use unique names within each file. A timeout, an exception or a changed test list leaves the result inconclusive.

For example, an assertion on array length can miss a wrong count in the first record. Model Lens can sample small integers and booleans from simple `const` bindings in `test` and `it` callbacks, including nested plain data. It looks for a difference between copies and proposes a strict assertion near the binding. This requires a local `assert` import from Node's assertion module. The verifier reruns the uninstrumented test with the proposed assertion, checks the exact failing line on altered code, then confirms a restored copy passes. It can also write a standalone .test.mjs file for a named single-argument ESM export with a simple comparison or ternary. Confirm your normal suite discovers any new file.

If a scenario needs your existing helpers, put **one test call** in a separate file and supply it via `--append-test` with a single `--test` file. For example, in a project with a `score` helper, the contents of ../edge.ts could be

```ts
test('both calls count', () => {
  assert.strictEqual(score(['a', 'b']).calls, 2)
})
```

The test runs at the end of a disposable copy of the existing file. Its new assertion must catch the change. To supply a standalone test file instead, use `--extra-test ../score-edge.test.ts`. Include imports relative to its destination in tests. A Node proposal runs alongside the selected originals. Inspect the exported diff before applying.

## Python and pytest

The verifier identifies possible changes using Python's syntax tree. It can drop simple field lookups, move comparison boundaries, flip booleans and swap selected arithmetic, comparison and logical operators. It prioritises field mappings and boundaries. A preview lists candidates before measuring reachability. An actual run selects from those reached by passing baseline tests, so the list can differ.

Each invocation gets a fresh copy, temporary home, reduced environment and the checkout and src directory on the import path. Pytest plugin autoload, cache and configured addopts are disabled. A bundled observer records test outcomes and which lines each test reached in the main thread. Code executed only in subprocesses, other threads or during collection can be missed. A line hit does not mean every expression on that line executed.

Both engines default to five changes in 90 seconds with 60 seconds per test run. Deep mode allows 25 changes, 600 seconds and up to three independent patch proposals. Budgets include control and proposal runs. File copying, cleanup and process shutdown can add time.

Model Lens reruns a focused group of passing tests against unchanged code when it differs from the baseline, then runs it against the modified copy. Only a test assertion with matching discovery and execution counts as a catch. Unexpected exceptions, timeouts, changed discovery, missing hits and skip changes are inconclusive. A test can be flaky. Reproduce surprising results before acting.

## Review and improve

A report directory contains report.html, audit.json and any independently verified test patches. Use a fresh folder on each run. Inspect a patch and confirm the expected value against the requirement. These checks demonstrate a difference in behaviour. They cannot establish which behaviour is correct.

- For simple numeric or boolean field mappings, the runner can propose an assertion based on values observed at the end of an unparameterised test function. This requires a local variable or a value in a dictionary, nested list, tuple or object field and a final assertion. The verifier also handles simple one-argument integer thresholds and conditional returns by testing the exact boundary.
- For more involved Python behaviour, write a new test in a file outside the checkout. Use a unique name such as test_refund_limit.py and pass `--extra-test path/to/test_refund_limit.py` with the same selection. The runner places it alongside the first selected test under a tests directory, preserving case and nested folders. Otherwise it uses the top-level tests directory in the temporary copy. Prefer a single focused function. The candidate must pass alongside the selected originals and independently, then fail by assertion on the altered code. Use `--no-patches` to disable proposals.
- Review each patch separately. Generated patches can overlap. Re-audit after applying one. With the example output folder above, use `git apply --check lens-runs/review/test-01.patch` before `git apply lens-runs/review/test-01.patch`. Run the full project suite afterwards.

## Confirm the combined patch

Run `model-lens confirm lens-runs/review --all --plan` to preview all recognized test files. Without `--all`, confirmation uses the complete files selected by the audits. Use `--test` to specify files, including quoted Node filename patterns. Include any file the patch will modify. Run from the original Git root or pass `--repo PATH`. Only run reports and tests you trust.

```sh
model-lens confirm lens-runs/review lens-runs/edge --all --seconds 300 -o lens-runs/checked
git apply --check lens-runs/checked/tests.patch
```

Supply one or more audit output folders from the same snapshot and runner. Confirmation only processes verified test improvements. It rejects a changed snapshot, ambiguous edits or conflicting proposals. It checks the original suite against each change and omits fixes that existing assertions already cover. It then checks the combined patch on the unchanged code, each simulated change and the restored original. Each retained change must fail at its proposed assertion, accounting for shifted line numbers.

The output includes report.html and confirmation.json. Exit 0 means a verified patch or no patch needed. Exit 2 indicates invalid input or blocked confirmation. No patch is exported for skipped tests, non-assertion failures or incomplete verification. Use `--test` to restrict the group if necessary. The default budget is 300 seconds total with up to 90 seconds per run. `--all` selects pytest filenames or Node test filenames containing a node:test reference. It does not run package scripts, browser rehearsals or every possible framework.

## Evidence from earlier work

`model-lens history . --count 12` lists recent supported commits with a sample source file and any accompanying test filenames. Inspect an old fix, then target its current behaviour with `audit --file`. History selection does not replay past commits.

`model-lens evidence .` optionally reads the current Windows Codex command history format from CODEX_HOME or ~/.codex. It examines up to 300 recent commands mentioning pytest at the exact checkout root, and reports recognised summary counts, dates and shell exit codes. It flags a successful shell command that printed a failing summary. A script may intentionally test a failure or run multiple suites. Missing, truncated or redirected output cannot corroborate a claim. The command never executes recorded commands, reads chat messages or establishes the current state of the code. Other formats may be unsupported.

## Automation

Use `--json` for structured results. With `--ci` an audit exits 0 only if all supported candidates in scope were caught, 1 for findings needing review, and 2 for setup errors or incomplete coverage without findings. Review takes precedence over incomplete coverage. Without `--ci`, a completed report exits 0 even with findings or incomplete coverage. A blocked baseline or invalid input exits 2.

For a trusted CI job with test dependencies installed, run `model-lens audit . --base HEAD^ --ci --json`. Require a non-shallow checkout with the base available. Keep artifacts internal. The repository's original composite Action handles legacy evaluation bundles and does not run this audit.
