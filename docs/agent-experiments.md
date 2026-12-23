# Agent Experiments

[Offline case study](agent-study.md) · [Security](../SECURITY.md#agent-experiments) · [Contracts](../src/modellens/agent/contract.py) · [Methods](methodology.md#agent-experiments)

For a terminal, visible tests, ChatGPT login and a full effort comparison, see [native benchmarks](native.md). This guide uses the structured editor and confirmatory design by default.

Test one change to a coding agent on your repository. Each task starts at a pinned commit. A separate grader checks the edit. Tuning selects at most one challenger. Only a fresh held-out comparison can recommend it.

## Install from this source revision

Python 3.11+ and Git are enough to install from source. The published v1.0.0 wheel predates this feature. Use a new virtual environment or the checkout's locked environment.

```sh
git clone https://github.com/Itskorrah/model-lens.git
cd model-lens
uv sync --locked --python 3.13
uv run --no-sync model-lens agent demo --open -o lens-runs/agent-demo
```

For use in another repository, install from this checkout with `python -m pip install .` in your chosen virtual environment. The demo works offline once installed, even outside Git. Run `model-lens agent --help` for discovery. All subcommands accept `--json`.

## From a fix to a real Codex experiment

Use a reviewed, locally available repository. Run the following from its root with Model Lens installed. The planning commands read Git objects and configuration only. No checkout, tests, provider calls or repository hooks are needed.

```sh
model-lens agent init . --out .model-lens
model-lens agent inspect . --json
model-lens agent suggest .model-lens/experiment.toml
model-lens agent import-git --commit HEAD --out .model-lens/tasks
```

Choose a fix SHA instead of `HEAD` if needed. Repeat import for other independent fixes, or supply `START..END` using hexadecimal commit IDs for up to 20 commits. Merges need `--parent SHA`. Root commits, submodules, binary inputs and unsafe or oversized paths are unsupported. Import writes drafts and never uses messages or solution diffs as instructions. It guesses code and test paths. Review every field, especially guesses containing `review`. Remove unsuitable drafts from the tasks directory. Keep controls and evidence out of version control.

For a copyable example with actual history, run the [fixture creator](../examples/agent/history.py) in the Model Lens checkout, then work in its newly created repository. It performs the same import and review steps on known synthetic commits.

```sh
python examples/agent/history.py lens-parcel --image python@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534
cd lens-parcel
docker pull python@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534
model-lens agent inspect .
model-lens agent suggest .model-lens/experiment.toml
```

### Review tasks and supply commands

Each UTF-8 line of `.model-lens/tasks/*.jsonl` is one object. Keep the real `base` and `fix` from import in place of the example hashes. This example uses two unittest classes from the fix. An independent reviewer should confirm that the checks really test the request. Never embed expected code in the description.

```json
{"version":1,"id":"stock","base":"0000000000000000000000000000000000000000","fix":"1111111111111111111111111111111111111111","description":"Keep the sign of inventory adjustments.","family":"stock","group":"repair","split":"tune","files":["parcel.py"],"edit":["parcel.py"],"protected":["test_review.py"],"target":{"argv":["python","-m","unittest","test_review.Target"],"count":1,"success":"OK","failure":"signed adjustment"},"regression":{"argv":["python","-m","unittest","test_review.Existing"],"count":1,"success":"OK","failure":"AssertionError"},"critical":true,"timeout":60,"reviewed":true}
```

- `files` lists all visible source and dependencies from the parent, including context that cannot be edited. `edit` contains exact permissible names, including any allowed new paths. Omitting a file from that list makes it read-only. Renames require both paths. `protected` lists every private test and harness file restored from the fix for grading. The solution is restricted to the permitted changes. Omit unrelated files, credentials, answers, future metadata and benchmark material.
- For author-written tasks without a fix, omit `fix`, pin `base` and give `manual` a short provenance note describing independent validation. Supply protected tests in the base tree. Calibration still requires the intended base failure and passing regression suite. Manual evidence lacks a machine-checked positive control.
- Use separate `argv` arrays, with no shell interpolation. Require a specific assertion substring, a success marker, and an exact test count. Supported discovery evidence is one standard `Ran N tests` line or one `LENS_TESTS=N` line emitted by your reviewed wrapper. Use exit 0 on success and 1 on assertions. Skips, unrelated failures, timeouts, setup errors, zero tests and changed counts invalidate the result. Count checks cannot detect a malicious substitution of equal size.
- Set `reviewed` only after inspection. Choose `tune` or `test` by independent family before running. IDs, fixes and normalised descriptions must be unique. Use `group` for slices and `critical` for must-pass tasks. The starter requires five tasks in each phase. The two-task fixture is a plumbing check with a deliberately small evidence floor.

### Freeze profiles

For a **live** experiment set `provider = "codex"` and `objective = "quality"` in the top level of the generated TOML. Keep the generated `guidance` SHA. Set `seconds = 120`, `repeats = 1`, `retries = 0` and optionally `max_tokens = 100000` at the top level. Choose a supported model ID explicitly for upgrades, otherwise the installed provider's default applies. Use the same immutable image for calibration and run. For the fixture keep its profile and limits. For your own project replace its profile with a suggestion or an explicit change. Example alternatives follow. Copy only the entries you intend to test.

```toml
[[profiles]]
name = "shorter"
path = "AGENTS.md"
lines = [3]

[[profiles]]
name = "alternative"
path = "AGENTS.md"
lines = [4]
replace = "Consider signed returns."

[[profiles]]
name = "less-effort"
effort = "low"
```

Each overlay starts at `current`. Lines are one-based against that exact guidance revision, independent of older code snapshots. The [fixture guide](../src/modellens/agent/demo.py) has a duplicate on line 3 and explicit optional prose on line 4. A single eligible sentence or a list of eligible lines can be removed. Replacement requires one `Optional: ` line and must reuse its words or a small set of neutral writing terms. A narrow grammar recognises short English preferences such as `Prefer short explanations for small changes.` It skips command syntax, safety terms, tests, scoped conditions and ambiguous formatting. Review even apparently harmless edits. No safe suggestions means supply a different effort or model, or deliberately mark an optional preference in a new guidance commit.

To isolate one skill, use `omit_skill = ".agents/skills/example/SKILL.md"` alone in a named profile. Its author must have included `<!-- model-lens: optional-skill -->` on its own line. The runner withholds that text without deleting anything. To hold guidance fixed across model versions, put `model` in the top level and a different `model` in a profile. Supported effort requests are `low`, `medium`, `high`, `xhigh` and `max`, subject to the CLI and model. A change of both model and effort is flagged. Identical variants are rejected. At most seven alternatives can compete.

### Calibrate, plan and run

Build your project's dependencies separately in a reviewed Linux image and pin it by digest. The example Python image works for the standard-library fixture. Docker must already have the image locally. Review the commands and scope **before** allowing execution. The two calibration passes compare base and fix with the same protected harness. Quarantined tasks block execution. Fix the setup or remove them and recalibrate.

```sh
model-lens agent plan .model-lens/experiment.toml --json
model-lens agent calibrate .model-lens/experiment.toml --allow-exec
```

For the CLI smoke path use a disposable, non-sensitive copy of the fixture. Set the provider and objective as above. Supply `CODEX_API_KEY` to the Codex invocation through your own environment manager. Live calls send the selected material to the provider and may incur charges. Two profiles on the two fixture tasks need at most **four** invocations. For a larger reviewed task set raise the explicit cap only after checking the plan.

```sh
model-lens agent run .model-lens/experiment.toml --allow-exec --allow-live --max-attempts 4 --private --open -o lens-runs/trial
model-lens verify lens-runs/trial
model-lens share lens-runs/trial -o findings.md
```

For Claude Code change `provider` to `"claude"`, use `CLAUDE.md` or a settings-only profile, and supply `ANTHROPIC_API_KEY` instead. A smoke run can tie or fail. Provider availability and model performance have not been validated live. Without Docker, `--trusted-local` on **both** calibration and execution is a separate opt-in for completely trusted fixtures only. Never use it to grade untrusted model edits on a workstation.

The serial runner reserves each invocation before launch. `--max-attempts` defaults to 24, including failed calls and up to two configured retries. `seconds` bounds each agent subprocess. Task `timeout` bounds each grader command. The plan totals these caps before process and setup overhead. One CLI invocation may make several service requests. Token limits stop further work after reported usage reaches the threshold. A call can overshoot it. Missing usage blocks a requested token limit. `budget_usd` is refused because these CLIs cannot guarantee a hard spend ceiling. Provider billing may include failed or interrupted calls.

After interruption repeat the identical command with `--resume` and the same destination. A sibling journal stores completed work and the selection lock. Changed inputs, environment or bounds invalidate it. For an invocation interrupted in flight, reconcile billing externally, then add `--reconcile` to count it as failed without repeating it. A completed, capped bundle stays blocked. Use a new destination for a new experiment.

### Inspect, export and reverse

Open `report.html` via `file://`. Filter regressions and compare attempts. `--private` retains bounded code diffs. The report always contains task and guidance text, changed paths and content hashes. Large private diffs are truncated at 24,000 characters. For the fixture use a task and profile actually present in the run. A diagnostic rerun cannot promote a configuration.

```sh
model-lens agent rerun lens-runs/trial --task tune --profile concise --allow-exec --allow-live --max-attempts 1 --private -o lens-runs/recheck
model-lens agent export lens-runs/trial --patch -o proposed.patch
git apply --check proposed.patch
git apply proposed.patch
git apply --reverse --check proposed.patch
git apply --reverse proposed.patch
```

Apply only after human review, ideally on a clean branch. Export reconstructs the patch against the original SHA-256 hashes. It refuses stale files and settings-only changes. When a profile combines instructions and runner settings, only an experimental text patch can be exported. Confirm the isolated text change separately before recommending it. Repeat export before applying if files might have changed. Git context matching alone does not enforce the hashes. A blocked patch requires `--experimental concise` and carries an experimental label. The benchmark never applies a proposal to the repository.

Optional **live** rewrite, using an existing matching, single optional-line profile, takes one invocation. `model-lens agent rewrite .model-lens/experiment.toml lens-runs/trial --profile optional-2 --allow-live` sends only the marked line and tuning rates. Review the resulting suggestion, then start a new experiment with fresh confirmation families. It never modifies the guidance or the configuration.

### After a model upgrade

Freeze tasks, commands, environment, repetitions and guidance. Record explicit old and new model IDs. Repeat with a new output directory. Use `model-lens agent compare lens-runs/trial lens-runs/upgrade --profile current --json` for a paired exploratory comparison when both have complete held-out runs. Reused hold-outs cannot authorise another change. To make a fresh decision, reserve unseen families. Local exposure markers use hashes in `~/.local/state/model-lens/observed-v1`. They cannot detect observations on other machines, public training data or all related prompts. Track exposure across the team yourself.

## Python API and other providers

```python
from pathlib import Path
from modellens.agent import analyse, replay, save, verify

sample = replay()
assert analyse(sample).verdict == "Keep current"
save(sample, Path("lens-runs/sdk-agent"))
evidence, decision = verify(Path("lens-runs/sdk-agent"))
assert decision.test["concise"].paired.regressions == 1
```

`load(config_path, root, "docker")` returns a `Design` and projected files. `plan(design)` is passive. Supply a design bound to `runtime(design)` via `model_copy(update={"runtime": runtime(design)})` for `calibrate(design, root, receipt)`. Explicitly calling this SDK function executes your reviewed grading commands. `run(design, root, out, allow_exec=True, allow_live=True, receipt=receipt, cap=24)` checks the receipt. `verify`, `compare` and `export` use saved evidence.

In structured mode, to supply another trusted Python adapter pass `runner=...` to `run`. Implement the [Runner protocol](../src/modellens/agent/runners.py) with a stable `version` and `run(request, workspace, seconds) -> Reply`. Honour the deadline, model and effort. Accept only the exposed `Request`, never fetch history, use a fresh session and keep credentials out of tools. Return a map of full UTF-8 replacements or null deletions, or edit the disposable workspace and return an empty map. Report measured usage and a sanitised action list, leaving unknown fields unset. Report estimated spend separately. Use `failure="provider"` for a failed call. Custom Python runs with host access and must be audited. Choose the appropriate instruction projection in `provider`. No config can dynamically import Python.

## CI

`model-lens agent replay BUNDLE --ci -o FRESH` validates and rescores saved evidence offline. `model-lens gate BUNDLE` uses the same release decision. The [tested composite action](../.github/workflows/ci.yml) accepts an additional input. Example for a checkout containing this action and controlled replay evidence follows.

```yaml
- uses: ./
  with:
    agent-replay: 'true'
    config: lens-runs/pass
```

Use a reviewed full commit SHA for an external action. The action supplies no execution flags and sends only aggregate Markdown to the job summary. Decisions are `pass` (0, recommended), `block` (1, keep or insufficient) and `error` (2, invalid or setup failure). Verification alone checks integrity and can succeed on a blocked run. Never run submissions or expose provider keys in a pull request workflow.
