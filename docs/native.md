# Benchmark a coding agent on your repository

Choose an effort level, check a model upgrade or remove a costly instruction. Compare the same reviewed tasks and inspect the actual edits. Keep a separate set of independent families for any adoption decision.

[Install from source](agent-experiments.md#install-from-this-source-revision) · [Architecture](architecture.md#native-execution) · [Security](../SECURITY.md#native-terminal-and-chatgpt-login) · [Statistical rules](methodology.md#native-comparisons-and-resource-objectives)

## Worked example

These observations are **synthetic**. No account, Git checkout, Docker or network is needed after installation. Use fresh output folders.

```sh
model-lens agent demo --benchmark --open -o lens-runs/effort
model-lens verify lens-runs/effort
model-lens agent rerun lens-runs/effort --task returns --profile current -o lens-runs/returns
model-lens share lens-runs/effort -o findings.md
```

Would the extra work have caught a signed-quantity bug? Parcel Desk scripts three behaviours on 12 tasks, one repeat each. The benchmark feeds the same comparison and reporting code used for live observations.

| Requested effort | Passed | Mean tokens | Agent time | Critical failures |
| --- | ---: | ---: | ---: | ---: |
| high (current) | 11/12 | 1,373 | 5.86 s | 1 |
| xhigh | 12/12 | 1,823 | 9.06 s | 0 |
| max | 12/12 | 2,273 | 12.26 s | 0 |

Select **xhigh** as baseline, compare **high**, then filter **Regressions**. The returns edit clamps a negative adjustment to zero. The positive-quantity regression check still passes. Only the target catches the lost return. Against high, xhigh gains 8.3 percentage points with a paired 95% interval from −30.5 to +42.7. Against max it uses 19.8% fewer simulated tokens at the same observed pass rate. **Exploratory** means no change is recommended. The sample cannot establish equivalence or predict real provider performance.

[![Offline benchmark showing paired results and the resource frontier](images/benchmark.png)](images/benchmark.png)

[Mobile view](images/benchmark-mobile.png) · [Separate confirmation example with both blocked and accepted proposals](agent-study.md)

## First Codex benchmark

From a source checkout with `uv sync --locked --python 3.13` completed, create a disposable, non-sensitive repository. The generator commits two base/fix pairs, imports reviewed tasks and includes one visible test. It makes no model calls. The plan reads objects without running the project.

```sh
uv run --no-sync model-lens agent doctor
uv run --no-sync python examples/agent/history.py lens-runs/parcel-smoke --native
uv run --no-sync model-lens agent benchmark lens-runs/parcel-smoke --auth subscription --efforts high,xhigh --max-attempts 4 --seconds 120 --plan
```

Prepare a trusted local Linux Docker engine and pull the example image separately. To test the architecture **without a provider**, run the scripted terminal agent. It lists and reads files, runs visible tests, edits the working tree with sed and reruns tests. The grader runs protected checks in separate containers. This tests transport and grading. The scripted agent ignores effort and provides no token measurements.

```sh
docker pull python@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534
uv run --no-sync model-lens agent benchmark lens-runs/parcel-smoke --provider fixture --allow-exec --private --max-attempts 4 -o lens-runs/terminal
uv run --no-sync model-lens verify lens-runs/terminal
```

**Optional live step.** This uses your provider allowance. Use a supported Codex CLI with an existing clean ChatGPT login. If doctor flags personal guidance, use a separate writable `CODEX_HOME` outside the repository and temporary directory. For example in PowerShell run `$env:CODEX_HOME = "$HOME/.codex-lens"`, create the directory if needed and run `codex login` there with that environment variable set. On Linux use `export CODEX_HOME="$HOME/.codex-lens"`. Never copy authentication files. Check `codex login status`. The CLI must identify a ChatGPT session. API keys are omitted in subscription mode. A CLI that cannot honour the authentication or isolation controls is incompatible.

```sh
uv run --no-sync model-lens agent benchmark lens-runs/parcel-smoke --provider codex --auth subscription --efforts high,xhigh --repeats 1 --seconds 120 --max-attempts 4 --allow-exec --allow-live --private --open -o lens-runs/codex-smoke
uv run --no-sync model-lens verify lens-runs/codex-smoke
```

Four serial CLI invocations at most, no Model Lens retries. Allow extra time for calibration, grading and container management. Each invocation may include many provider requests. The cap cannot guarantee a quota or financial limit. Add `--model` with your exact supported ID to both commands to pin a request. Otherwise the CLI chooses its default. Missing confirmation of the effective model or effort appears as unverified. Subscription usage is separate from API billing. For API billing explicitly use `--auth api` and supply `CODEX_API_KEY` to the invocation via your environment manager. Never put keys in TOML, task text or arguments.

## Your repository

Install the source version into a virtual environment and run the installed CLI in the target repository. Keep the checkout clean. The first two commands are read-only. The third writes an editable configuration and drafts without executing a benchmark.

```sh
model-lens agent inspect .
model-lens agent benchmark . --history 20 --efforts high,xhigh,max --plan
model-lens agent benchmark . --history 20 --auth subscription --efforts high,xhigh --prepare
```

History examines 1–50 recent commits. Five points require existing source and changed tests, two reward changes of at most four files and one rewards a recognised subject. Categories, suggested context, manifests and unittest commands are heuristics. Root commits, ambiguous merges, oversized changes and unsuitable tests are quarantined. See [explicit import and checks](agent-experiments.md#from-a-fix-to-a-real-codex-experiment) for other cases. A useful fix may need a hand-authored task.

1. Review `.model-lens/tasks/*.jsonl`. Move unsuitable drafts out. Replace each REVIEW prompt with the expected behaviour and edge cases. Do not reveal how the fix works. Give related changes the same family. Keep future confirmation tasks completely outside this exploration directory.
2. Specify `files` from the base, including visible tests and dependencies, and the exact `edit` allow-list. Keep hidden tests in `protected` from the fix. Check for leaked answers in guidance, visible tests and context. Set independent `target` and `regression` argument arrays, counts and assertion markers. [Parcel Desk](../examples/agent/history.py) supplies a complete example. Mark `reviewed` true only after review.
3. Use `--image` on both plan and run for a prepared digest-pinned Python image with your dependencies, /bin/sh and toolchain. No dependency downloads occur during attempts. Check all exposure, paths, resource bounds and grading commands. Each run calibrates twice on the base and known fix before proceeding. Setup failures, flaky results, empty discovery and incorrect failure signatures block execution. Manual provenance is available for reviewed tasks without a fix.
4. With at most five reviewed tasks, two profiles and two repeats the following cap suffices. A new invocation uses HEAD for guidance. For a frozen configuration use the TOML workflow below.

```sh
model-lens agent benchmark . --tasks .model-lens/tasks --auth subscription --efforts high,xhigh --repeats 2 --seconds 120 --max-attempts 20 --plan
model-lens agent benchmark . --tasks .model-lens/tasks --auth subscription --efforts high,xhigh --repeats 2 --seconds 120 --max-attempts 20 --allow-exec --allow-live --open -o lens-runs/trial
```

### CLI reference

- `agent doctor --json` reports installed binaries, login category, key availability, modes, controls, missing dependencies and remedies. It never requests a completion.
- `agent benchmark --help` lists options. `--prepare` writes `benchmark.toml` beside the tasks directory. The shortcut constructs its own configuration from flags. Use `agent plan`, `calibrate` and `run` to apply edited TOML. `--history` always stops before execution.
- `--private` includes source diffs in the local report. Even default bundles can contain private task text, file names, instruction diffs and tool metadata. Use `share` for aggregates only. `--json` produces machine-readable results.
- Press Ctrl+C to cancel. Repeat the identical command with `--resume` and the same output path. Completed calls are skipped. For an interrupted call check provider records first, then add `--reconcile` to count it as failed without retry. This seals an invalid run. Changing the experiment invalidates the journal. Serial scheduling avoids concurrent reservations and per-account rate races within a run.
- `--ci` returns 0 for a recommendation, 1 for exploratory or blocked decisions and 2 for invalid evidence or setup. Verification can succeed on a blocked run.

## Confirm one change

Use a separate task set containing tuning and fresh held-out families. Run `model-lens agent suggest .model-lens/benchmark.toml`. Review each reason, downside and exact diff. Start with the generated TOML, set `experiment = "confirm"`, keep the frozen guidance SHA and **replace** the effort profiles with one or more isolated alternatives. For example use the following settings for the duplicate line in the fixture, adjusting the line for your own repository. Declare limits before seeing any results.

```toml
objective = "tokens"
min_gain = 100.0

[limits]
min_cases = 20
min_pass_rate = 0.95
max_regressions = 0
max_drop = 0.05

[[profiles]]
name = "deduplicated"
path = "AGENTS.md"
lines = [3]
```

Replace existing top-level keys rather than duplicating them. These illustrative limits require much more evidence than the smoke test. Use `quality`, `tokens`, `latency_ms`, `cost_usd`, `estimated_usd` or `balanced`. See [the exact rules](methodology.md#native-comparisons-and-resource-objectives). `max_tokens` at top level stops after observed consumption, including retries. Unknown usage stops a capped run. Hard financial ceilings are refused.

```sh
model-lens agent plan .model-lens/benchmark.toml
model-lens agent calibrate .model-lens/benchmark.toml --allow-exec
model-lens agent run .model-lens/benchmark.toml --allow-exec --allow-live --max-attempts 100 --open -o lens-runs/confirm
model-lens verify lens-runs/confirm
model-lens agent export lens-runs/confirm --patch -o proposed.patch
git apply --check proposed.patch
```

Export requires the exact recommended text change and matching original hashes. Inspect and apply with `git apply proposed.patch`. Reverse with `git apply --reverse proposed.patch`. Mixed changes are flagged. An instruction patch alone cannot reproduce a model change. [Review optional guidance, skill removal and bounded rewrites](agent-experiments.md).

## Model upgrades and SDK

Keep the same tasks, guidance, checks, backend, image, resource limits and repeats. Change only the model ID and write a new output directory. Use `model-lens agent compare lens-runs/before lens-runs/after --profile current` for compatible evidence. This is descriptive. Confirm on new families before adoption. To compare models in one run set the baseline `model` at top level and a different `model` under a profile, holding effort fixed.

For explicitly estimated API USD, add one `[[prices]]` per requested Codex model with `version = 1`, `model`, `source` (published schedule and date), and numeric `input`, `cached` and `output` USD per million tokens. Uncached input is total input less cached tokens. Reasoning tokens already count towards output. No rates are bundled. A provider-reported estimate remains an estimate. Measured-cost optimisation needs actual reported spend.

```python
from pathlib import Path
from modellens.agent import benchmark_demo, comparison, history, save, verify

evidence = benchmark_demo()
save(evidence, Path("lens-runs/sdk"))
saved, decision = verify(Path("lens-runs/sdk"))
print(comparison(saved, decision)["frontier"])
# Inside a checkout only
print(history(Path("."), 10))
```

`doctor()` returns the passive capability report. `prepare(root, config, tasks_directory)` returns a design and materialised guidance for `plan(design)`. See the [execution SDK](agent-experiments.md#python-api-and-other-providers).

## Compatibility and troubleshooting

| Path | Authentication | Behaviour |
| --- | --- | --- |
| Codex native | Explicit ChatGPT or API | Ephemeral JSONL exec, instruction discovery and one networkless MCP terminal. Requires local Linux Docker. |
| Codex structured | Explicit ChatGPT or API | Isolated JSON edits with tools disabled. |
| Claude Code structured | ANTHROPIC_API_KEY | Bare print mode with tools disabled. Use `--provider claude --mode structured`. |
| Fixture native | None | Deterministic terminal commands on Parcel Desk. Requires Linux Docker. |
| Replay | None | Packaged offline synthetic data or verified local evidence. |

Consult [Codex exec](https://developers.openai.com/codex/noninteractive/), [authentication](https://developers.openai.com/codex/auth/), [configuration](https://developers.openai.com/codex/config-reference/), [instruction discovery](https://developers.openai.com/codex/guides/agents-md/), [MCP](https://developers.openai.com/codex/mcp/) and [Claude CLI](https://code.claude.com/docs/en/cli-reference). The adapter probes installed flags. It can request `low`, `medium`, `high`, `xhigh` or `max`, subject to CLI, model and account support. Older Codex versions can use compatible configuration keys when dedicated flags are missing. Missing isolation controls block execution. Ultra delegation and Persistent sessions conflict with independent single-agent attempts. Neither is mapped to an ordinary effort level.

- **CLI missing or incompatible** — use a trusted native executable on PATH. Windows batch wrappers are rejected. Check `exec --help` for JSON events, ephemeral mode, sandbox, config, rules, memory, tool and subagent controls. Use a clean login home if prompted. Managed policies must allow the configured stdio server.
- **Provider or tool failure** — check model entitlement, CLI compatibility, login and timeouts. No raw provider logs are retained. Unknown actions or conflicting reported Codex settings invalidate the attempt. Absence of a structured tool call cannot establish workspace access.
- **Docker unavailable** — start a local Linux engine and pre-pull the exact image. Check bind mount permissions and Python availability. Native mode refuses host grading. Windows and Linux support offline use. Docker CI targets Linux. macOS and Windows Docker configurations require separate validation.
- **Unexpected edits** — remove scratch files and generated caches before finishing. The reviewed text subset excludes symlinks, submodules, binary blobs, control files and history. Projects requiring a full checkout, network, background services or larger files may need a smaller task.

Codex 0.180.0-alpha.5 can wrap typed MCP events in generic Code Mode dispatch events. Model Lens recognises matched `exec` wrappers and tool discovery. Only completed calls to the configured Lens terminal count as workspace activity. Interactive requests and unexpected tools invalidate the attempt, even when the CLI exits successfully. Where a completed turn supplies usage, the attempt retains that usage even if the tool stream is rejected. The CLI may omit effective model and effort. In that case, the report shows only what was requested.

An invalid exploration shows individual measurements and checks without ranking profiles. Missing grades cannot establish a regression. To inspect an older invalid exploration with the updated viewer, use `model-lens agent replay lens-runs/trial -o lens-runs/review`. This writes a fresh report offline, preserves the recorded observations and leaves the original bundle intact. The verdict remains invalid (exit 2).

## Migration

The source version keeps structured editing, API authentication and confirmation as defaults for existing TOML. The new shortcut defaults to native exploration. Historical v1 workflow and agent evidence remains readable. New agent bundles are v2. Keep old evidence unchanged and start a fresh experiment instead of resuming a journal created by an earlier implementation. For the regression verifier and installation instructions, see the [project overview](../README.md).
