# Connect a system for workflow evaluation

For the current regression verifier, start with the [audit guide](audit.md). This guide covers the separate evaluation SDK and CLI.

For coding-agent comparisons, see [Agent Experiments](agent-experiments.md) for Git import, provider setup and the typed Python API.

[Home](../README.md) · [Methods](methodology.md) · [Reproduce the examples](reproduction.md) · [Security](../SECURITY.md)

Use a replay when you already have observations, a Python function when you control the workflow, or a chat endpoint to compare prompts. You can mix them. Start with a versioned baseline and an explicit failure definition.

## First experiment

```sh
model-lens init my-eval
model-lens check my-eval/suite.toml
model-lens run my-eval/suite.toml -o lens-runs/first --open
model-lens verify lens-runs/first
```

The starter has four hand-written cases, two recorded systems and an exact-match check. Change a response in `candidate.jsonl`, keep the case file fixed, increment the revision, and run it again.

```sh
model-lens run my-eval/suite.toml -o lens-runs/second
model-lens compare lens-runs/first lens-runs/second --system candidate -o lens-runs/change
model-lens gate lens-runs/change --json
```

An unchanged baseline and matching cases allow pairing. When a system changed names, add `--candidate NEW_NAME`. The comparison uses the first run's limits. Use `monitor` for different samples over time.

## Input contract

Use UTF-8, one JSON object per line, no header. The TOML file and all referenced data and Python files live in the experiment directory or its subdirectories. Inspect [a complete configuration](../examples/ci/suite.toml), [cases](../examples/ci/tickets.jsonl) and [observations](../examples/ci/candidate.jsonl).

**A case** defines the request and independent evaluation evidence.

```json
{"id":"q17","input":"Who owns Cedar?","expected":"Support","split":"test","features":{"kind":"named"},"groups":{"language":"English"},"sources":["cedar"],"checks":[{"kind":"retrieval","k":2},{"kind":"citations"}]}
```

- `id` is unique. Names and IDs use up to 64 ASCII letters, digits, underscores, dots and hyphens, beginning with a letter or digit. Reserve `selected` for the optimiser.
- `input` and `expected` can be any JSON value. Use strings for identifiers or integers beyond JavaScript's safe range if exporting from the browser.
- `split` defaults to `test`. Add `tune` cases to enable selection. Only use `features` available before inference. `groups` provides audit dimensions. Both map names to non-empty strings. Keep expected answers out of IDs and features.
- `sources` lists distinct relevant document IDs. Case checks are additional to the suite checks. Default suite check is `exact` against `expected`.

**A replay observation** stores prediction fields at the top level. Here the output is a string matching the case above.

```json
{"id":"q17","attempt":1,"output":"Support","review":false,"input_tokens":60,"output_tokens":2,"latency_ms":230,"cost_usd":0.0002,"steps":[{"name":"lookup","kind":"tool","status":"ok","agent":"router"}],"retrieved":[{"id":"cedar","text":"Cedar is owned by Support"}],"citations":[{"source":"cedar","quote":"Support"}]}
```

Supply every `(id, attempt)` once per system. Attempt numbering starts at 1 and defaults to 1. Represent a failed call with only `{"id":"q17","attempt":1,"error":"timeout"}`. Keep codes short and public-safe. Never drop failed requests. A missing field means unobserved. Use zero, false or an empty list only when measured. The numbers here are illustrative.

**TOML** names a case file, a suite and one or more systems. For example, save the objects above as `cases.jsonl` and `recorded.jsonl` alongside this `suite.toml`.

```toml
cases = "cases.jsonl"

[suite]
name = "Ownership"
version = "1"
baseline = "current"
repeats = 1
review_usd = 4.0

[suite.limits]
min_pass_rate = 0.90
max_regressions = 0
max_operating_usd = 0.01

[[systems]]
name = "current"
revision = "catalogue-1"
kind = "replay"
file = "recorded.jsonl"
```

That single case is a format example. Use many representative cases and set `min_cases` for a real decision. Add `[[suite.checks]]` tables to replace the default. The complete [check and limit reference](methodology.md) covers classification, action sequences, schema, review, retrieval and slice checks.

## Trace an agent

Wrap a trusted callable in a file such as `adapter.py`. A `Request` carries only `id`, `input`, `features` and `attempt`. The following adapter works with the ownership case above.

```python
from modellens import Citation, Document, Prediction, Trace


def predict(request):
    trace = Trace(agent="router")
    catalogue = {"cedar": "Support"}
    key = str(request.input).removesuffix("?").split()[-1].casefold()
    team = trace.call("lookup", lambda: catalogue.get(key))
    return Prediction(
        output=team,
        review=team is None,
        retrieved=[Document(id=key, text=f"Team: {team}")] if team else [],
        citations=[Citation(source=key, quote=team)] if team else [],
        steps=trace.steps,
        cost_usd=0.0,  # Assumes no billable calls. Excludes infrastructure.
    )
```

Append to `suite.toml`.

```toml
[[systems]]
kind = "python"
name = "lookup"
revision = "dictionary-1"
file = "adapter.py"
function = "predict"
```

```sh
model-lens check suite.toml
model-lens run suite.toml --allow-code --target lookup --ci
```

Python adapters execute with your process permissions. `check` validates the data and paths without importing adapters or sending requests. Test execution in an isolated environment. In your real application, create one `Trace` per attempt, await all work, and return a `Prediction`. Wrap calls with `with trace.span("review", kind="delegate", agent="reviewer"):` or `trace.call`. Kinds are `tool`, `model`, `delegate` and `retry`. Exceptions record an error and propagate. Handle recoverable exceptions in the application and return the full trace. `trace.denied("publish")` records a refusal your application already enforced. Optional `detail` text is included verbatim.

For coding agents, run builds and tests in your own disposable environment. Return a structured outcome such as `{"build":true,"tests":true,"scope_ok":true}` from that harness. Check fields against independent results, record each tool attempt and include failed tasks. Do not execute generated commands inside the evaluator. Use different tasks or repositories for confirmation, and keep revision IDs for prompts, tools and harnesses.

## Compare a chat endpoint

Use a separate text-answer suite or wrap the call in Python to provide retrieval traces. The chat adapter alone returns text or parsed JSON and available usage. A minimal system table for an existing local server looks like this.

```toml
[[systems]]
kind = "chat"
name = "short"
revision = "qwen-local-p1"
endpoint = "http://127.0.0.1:8080/v1/chat/completions"
model = "qwen-local"
system_prompt = "Return just the queue name."
prompt = "Choose bug, planning or support. Message: {{input}}"
temperature = 0.0
max_tokens = 12
seed = 42
timeout_s = 60
response = "text"
```

Add this to the starter config, substitute a model available on your server, then run from the parent directory.

```sh
model-lens check my-eval/suite.toml
model-lens run my-eval/suite.toml --allow-chat http://127.0.0.1:8080/v1/chat/completions --target short
```

Every configured system runs, including when `--target` selects just one decision. Check the request count before authorising a paid endpoint. Repeat `--allow-chat` for each exact URL. Only loopback permits HTTP. Use `--key-env VARIABLE_NAME` for a bearer token when there is a single endpoint. Do not put keys in TOML or the command. The Python SDK equivalent is `chat(ChatConfig(...), api_key=...)`.

The protocol expects one non-streaming `choices[0].message.content` string. `response = "json"` parses that string strictly. It does not request provider-enforced schema generation. `token_field` defaults to `max_tokens` and also accepts `max_completion_tokens`. Both `input_per_million_usd` and `output_per_million_usd` must be supplied to estimate cost from reported usage. No automatic redirects or retries. Socket timeout defaults to 60 seconds, response limit is 4 MiB. For vendor-specific authentication, tool calls, streaming or pricing, write a Python adapter or import outputs. [Local capture instructions](reproduction.md#record-local-model-responses) show the tested integration.

## Extend scoring

Register a Python function by name. Scorers receive copies of the case and prediction and must return a boolean. A scorer exception aborts the evaluation. Keep scorer versions in suite notes and in source control.

```python
from modellens import Case, Check, Prediction, Suite, System, evaluate, analyze

suite = Suite(name="Tolerance", baseline="rounding", checks=[Check(kind="custom", value="near")])
run = evaluate(
    suite,
    [Case(id="a", input=1.24, expected=1.24)],
    [System("rounding", lambda r: Prediction(output=round(r.input, 1)), "1")],
    scorers={"near": lambda c, p: abs(c.expected - p.output) <= 0.05},
)
assert analyze(run).assessments["rounding"].accepted
```

## Choose and run a route

Under `[suite]`, set `objective = "steps"`, `route_features = ["layout"]` and `min_route_cases = 10`. Populate `features.layout` for all cases and assign a separate tuning set. Without route features, tuning still selects among whole systems. The [demo](../src/modellens/demo.py) shows a complete design.

```python
from modellens import bind, evaluate, load_bundle
from modellens.demo import workflows
from examples.migration.verify import challenge

run, report = load_bundle("lens-runs/demo")
routed = bind(report.policy, workflows())
suite = run.suite.model_copy(update={"route_features": []})
fresh = evaluate(suite, challenge(), [workflows()[0], routed])
```

Run this last snippet from the source checkout after the README demo. [The full example](../examples/migration/verify.py) saves the comparison. `bind` checks names and revisions, rejects blocked policies and requires live components. Use immutable revisions. The route requires the named feature, but any unseen value takes the `else` branch. Validate the value domain in your application. A policy is never automatically deployed.

![Policy shortlist and held-out limits](images/policy.png)

## Use in CI

Check out your repository first. The supplied [Linux composite action](../action.yml) installs locked dependencies in a temporary environment, evaluates replay files, writes an aggregate step summary and fails the job on a block. Use reviewed, non-sensitive fixtures.

```yaml
name: Evaluate
on: [push, pull_request]
permissions:
  contents: read
jobs:
  replay:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
      - uses: Itskorrah/model-lens@v1.0.0
        id: lens
        with:
          config: eval/suite.toml
          target: candidate
```

Pin the release commit SHA for audited environments. Omit `target` for automatic selection. Outputs include `decision` and a runner-local `bundle` path on completed evaluations. Protect logs, runners and evidence. The action does not publish your reports. For other CI systems install the wheel and use `model-lens run eval/suite.toml --ci --target candidate`.

## Commands and outputs

| Command | Behaviour |
| --- | --- |
| `demo`, `init [dir]`, `check [config]` | Run a local study, create starter files, or validate inputs. Default config is `suite.toml`. |
| `run [config]` | Evaluate all systems. `--jobs 1` is the default, up to 64. Ensure thread safety and rate capacity. |
| `gate DIR` | Recompute a saved decision. `--target NAME` overrides the selected policy, single alternative or only system. Multiple alternatives without tuning require an explicit target. |
| `verify DIR` | Verify hashes, trial completeness, built-in checks, selection and summary of an evaluation. |
| `route DIR KEY=VALUE ...` | Show the chosen component without making a model call. |
| `focus DIR [--target NAME] [--regressions]` | Export test failures or newly broken cases to JSONL. Treat these as development data thereafter. |
| `share DIR` | Export aggregate Markdown with generic system labels. Review small counts. |
| `compare OLD NEW --system NAME` | Reassess paired observations under the original contract. |
| `monitor REF LATER ... --system NAME` | Compare labelled windows to the first. `--max-drop 0.05 --max-shift 0.20` are the defaults. |

`demo`, `run`, `compare` and `monitor` accept `--open`, `--json`, `--ci` and `-o DIR`. Default destination is a fresh timestamped directory in `lens-runs`. `share` and `focus` accept `-o FILE` or print to standard output. `gate` and `verify` also accept `--json`. Use `--help` on any command.

A completed measurement normally exits 0 even when a gate blocks. `gate` and commands with `--ci` return 1 on a block, including no qualifying tuning policy or an alert in the latest monitoring window. Invalid configuration and verification failures return 2. Unhandled failures in trusted adapter imports can also terminate the process. Require a verified bundle before acting.

An evaluation contains `run.json`, `summary.json`, `report.html`, `decision.md`, `failures.jsonl`, optional `policy.json` and `SHA256SUMS`. Monitoring produces `history.json`, `report.html` and a checksum manifest. Keep source windows to rebuild it. The HTML contains its own data and works offline. [Mobile preview](images/mobile.png).
