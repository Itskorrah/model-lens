# Model Lens

[![Tests](https://github.com/Itskorrah/model-lens/actions/workflows/ci.yml/badge.svg)](https://github.com/Itskorrah/model-lens/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Itskorrah/model-lens?color=5746d8)](https://github.com/Itskorrah/model-lens/releases/latest)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-315886)](pyproject.toml)
[![MIT](https://img.shields.io/badge/license-MIT-08775d)](LICENSE)

**Is Extra High worth the extra tokens on your codebase?** A public leaderboard cannot test your AGENTS.md, skills and regression suite. Model Lens replays reviewed Git tasks, independently tests the edits and shows which configuration lost a passing task. Explore all profiles first. Only a fresh, locked comparison can recommend a change.

### Native agent benchmarks · source checkout

```sh
git clone https://github.com/Itskorrah/model-lens.git
cd model-lens
uv sync --locked --python 3.13
uv run --no-sync model-lens agent demo --benchmark --open -o lens-runs/effort
```

[![Offline effort comparison showing accuracy, usage, paired intervals and Pareto frontier for synthetic tasks](docs/images/benchmark.png)](docs/native.md)

The **synthetic** example gives xhigh and max 12/12 passes. High uses fewer tokens but breaks a critical return. This is an exploratory result. [Inspect the failure](docs/native.md#worked-example) · [Mobile report](docs/images/benchmark-mobile.png) · [Try four bounded Codex calls](docs/native.md#first-codex-benchmark)

Install this checkout with `python -m pip install .` in a fresh virtual environment. In your own repository, start without calling a model or executing its code.

```sh
model-lens agent doctor
model-lens agent benchmark . --history 20 --efforts high,xhigh,max --plan
model-lens agent inspect .
```

[Prepare, review and run tasks](docs/native.md#your-repository) or [optimise instructions](docs/native.md#confirm-one-change). Codex can explore, edit and test in a disposable Linux container. Choose subscription authentication explicitly to use a compatible ChatGPT login. API mode requires a key and may incur charges. The [v1.0.0 release](https://github.com/Itskorrah/model-lens/releases/tag/v1.0.0) predates agent experiments.

## Workflow evaluation

Model Lens runs your current workflow and its alternatives on the same cases. See exactly what improved, what regressed and what each attempt cost. Set release limits, let Model Lens search for a simpler route, then test its choice on held-out examples.

Works with recorded outputs, Python functions and chat-completions endpoints. The CLI, Python SDK and self-contained HTML reports run locally. No account, hosted dashboard or API key required for the demo.

[Try the interactive report](https://github.com/Itskorrah/model-lens/releases/download/v1.0.0/model-lens-demo.html) · [Connect a system](docs/guide.md) · [Engineering case study](docs/case-study.md) · [Methods](docs/methodology.md)

[![Model Lens comparing three coding workflows and a selected route. Five cases improved and five still fail.](docs/images/overview.png)](docs/images/overview.png)

## Agent Experiments · available from source

Did a shorter AGENTS.md, a skill or a model upgrade save work while breaking a task your agent used to solve? Turn local Git fixes into reviewed tasks, compare Codex or Claude Code configurations and independently grade their edits. Model Lens locks one challenger before testing it on fresh tasks.

From a [source checkout](docs/agent-experiments.md#install-from-this-source-revision) run the offline example. The v1.0.0 wheel below predates these commands.

```sh
uv run model-lens agent demo --open -o lens-runs/agent-demo
```

The shorter guide saved 21% of simulated cost but lost a critical return. Open **Inspect regression** to see the edit. [Worked example](docs/agent-study.md) · [Run on your repository](docs/agent-experiments.md) · [Execution boundaries](SECURITY.md#agent-experiments)

[![Agent Experiments showing the held-out regression and its independent checks](docs/images/agent.png)](docs/agent-study.md)

## Try it in a minute

Download the HTML above and open it locally, or use Python 3.11+ in a virtual environment.

```sh
python -m pip install https://github.com/Itskorrah/model-lens/releases/download/v1.0.0/model_lens_eval-1.0.0-py3-none-any.whl
model-lens demo --open -o lens-runs/demo
```

With [uv](https://docs.astral.sh/uv/), run it in an isolated environment in one command.

```sh
uvx --from https://github.com/Itskorrah/model-lens/releases/download/v1.0.0/model_lens_eval-1.0.0-py3-none-any.whl model-lens demo --open
```

The distribution is `model-lens-eval`, the import is `modellens` and the command is `model-lens`. Use the release wheel or [install from source](CONTRIBUTING.md). The similarly named `model-lens` package on PyPI is unrelated.

### Follow one decision

The demo runs three deterministic Python editing workflows on synthetic SDK migrations. Only the keyword for `client.fetch` should change. No generated code is executed.

1. In **Overview**, choose `direct`. One text replacement is cheap, but breaks 25 previously passing cases.
2. Choose **Selected policy** and open **Optimisation**. Of nine choices evaluated on 48 tuning cases, a layout rule met the limits with the fewest actions. On 80 held-out cases, it passed 75 against 70 for the baseline, averaging 2.125 actions against 4.375.
3. Click an orange tile. Both workflows missed a chain of aliases. Compare their edits and action traces.
4. [Challenge the rule](docs/case-study.md#1-when-the-cheaper-route-breaks). On eight new patterns the actual router passed only three. The failure changes the recommendation.

```sh
model-lens verify lens-runs/demo
model-lens route lens-runs/demo layout=module
model-lens focus lens-runs/demo --target direct --regressions -o regressions.jsonl
model-lens share lens-runs/demo -o findings.md
```

[![Case inspector showing the exact missing edit, expected code and two action traces](docs/images/inspector.png)](docs/images/inspector.png)

## Bring your own workflow

```sh
model-lens init my-eval
model-lens check my-eval/suite.toml
model-lens run my-eval/suite.toml --ci --open
```

Replace the starter cases and two response files with your own JSONL. Join on case ID and attempt, in any order. Or call your application directly.

```python
from modellens import Case, Prediction, Suite, System, evaluate, write_bundle

cases = [
    Case(id="a", input="Open", expected="open"),
    Case(id="b", input=" CLOSED ", expected="closed"),
]
systems = [
    System("current", lambda r: Prediction(output=r.input.lower()), "1"),
    System("candidate", lambda r: Prediction(output=r.input.strip().lower()), "2"),
]
run = evaluate(Suite(name="Label cleanup", baseline="current"), cases, systems)
report = write_bundle(run, "lens-runs/cleanup")
print(report.assessments["candidate"].paired.wins)  # 1
```

Each run gets a fresh directory. Open `report.html` locally, inspect `failures.jsonl` or have CI enforce the same decision. With `--ci`, exit 1 means a blocked decision and 2 means invalid input or execution setup. **Reports include raw case data.** Review aggregate exports before sharing.

| What you want to know | Where to start |
| --- | --- |
| Which retries, tools or handoffs changed? | [Trace an agent](docs/guide.md#trace-an-agent) |
| Did retrieval fail, or was a good source ignored? | [Directory experiment](docs/case-study.md#2-a-correct-source-and-a-wrong-answer) |
| Can a simpler system meet the limits? | [Learn and bind a route](docs/guide.md#choose-and-run-a-route) |
| Who gets referred for review, and how much work is that? | [Workplace study](docs/case-study.md#3-when-a-higher-score-still-blocks-release) |
| Did a release break existing cases? | [CI and historical comparisons](docs/guide.md#use-in-ci) |
| Is quality changing as requests change? | [Bikeshare monitoring](docs/case-study.md#4-a-forecast-that-degrades-over-time) |

## Inspect the evidence

[Download all four studies](https://github.com/Itskorrah/model-lens/releases/download/v1.0.0/model-lens-evidence-v1.0.0.zip) or [rebuild them](docs/reproduction.md) with the locked environment. The release contains 11 evaluation bundles and a monitoring report. Local Qwen responses are captured and replayed. The conventional classifiers are fitted during reproduction. [Reference outcomes](docs/evidence.json) exclude volatile timings.

Model Lens evaluates the checks you supply. A verbatim quote cannot establish factual correctness, a passing group threshold cannot establish fairness, and a route estimated from previous observations needs a fresh execution test. Read [how decisions work](docs/methodology.md) before trusting a gate.

[Architecture and design choices](docs/architecture.md) · [Security and privacy](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changes](CHANGELOG.md) · [MIT licence](LICENSE) · [Data and attribution](NOTICE.md)
