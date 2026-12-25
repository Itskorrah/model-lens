# Architecture and design choices

[Integration guide](guide.md) · [Decision rules](methodology.md) · [Case study](case-study.md)

## Regression verification

Start with the [audit guide](audit.md). The command layer in [audit/cli.py](../src/modellens/audit/cli.py) snapshots a trusted Git root and chooses a test runner. [plan.py](../src/modellens/audit/plan.py) and [javascript.py](../src/modellens/audit/javascript.py) identify editable syntax and preserve the original bytes. A trial runs one changed expression in a disposable copy. Pytest traces individual tests. The Node runner reads built-in coverage and structured test events for the selected group.

A passing baseline is required before interpreting simulated changes. The verifier distinguishes assertion failures from non-assertion errors, checks for stable discovery and records the exact assertion line for each proposed test. [confirm.py](../src/modellens/audit/confirm.py) reconstructs supported additions against the same snapshot, replays a wider selection, removes redundant proposals and checks the combined patch. The HTML and JSON reports, test patches and run metadata stay local. No model or service is involved.

The remaining sections describe the separate evaluation and agent experiment systems.

## Where Model Lens fits

The starting point was a repository review question. A change saves model calls but breaks a few cases. Can someone reproduce that decision from files, identify the exact regressions and try the chosen route in their application?

The ecosystem already offers several useful ways to work. [Langfuse](https://langfuse.com/docs/evaluation/experiments/data-model) connects dataset runs to observations. [MLflow](https://mlflow.org/docs/latest/genai/eval-monitor/) covers evaluation and monitoring. [Promptfoo](https://www.promptfoo.dev/docs/configuration/guide/) supports declarative tests. [Inspect](https://inspect.aisi.org.uk/tutorial.html) structures tasks around datasets, solvers and scorers. [DSPy MIPROv2](https://dspy.ai/api/optimizers/MIPROv2/) searches prompt instructions and demonstrations. [Evidently](https://docs.evidentlyai.com/metrics/preset_data_drift) offers distribution drift tests.

Model Lens focuses on a narrower workflow. Export paired observations from an existing stack, measure a simple alternative alongside a model, search a small set of auditable routing choices, and carry the same decision from a local HTML file to CI. Keep your tracing backend for long-lived spans, your training pipeline for fitting models and a specialist optimiser for generating candidates. Integration with those products is via user-supplied observations or Python code. No native connector or head-to-head performance advantage is claimed.

## Execution path

```mermaid
flowchart LR
  A[Cases + checks] --> B[Validate design]
  P[Replay / Python / chat] --> B
  B --> C[Execute and score attempts]
  C --> D[Complete paired matrix]
  D --> E[Tuning rows]
  E --> F[Lock one policy]
  D --> G[Test rows]
  F --> H[Verify limits]
  G --> H
  H --> I[HTML + JSON + CI decision]
  I --> J[Bind to live components]
  J --> K[Fresh evaluation]
  I --> L[Compare or monitor saved runs]
```

| Boundary | Responsibility |
| --- | --- |
| [Models](../src/modellens/models.py) and [adapters](../src/modellens/adapters.py) | Strict Pydantic contracts, file joins and explicit execution permissions. Unknown fields fail validation. |
| [Engine](../src/modellens/engine.py) and [trace](../src/modellens/trace.py) | Deliver a request without expected labels, record attempts and isolate scoring from predictor mutations. |
| [Checks](../src/modellens/checks.py) and [classification](../src/modellens/classification.py) | Independently score outputs, actions, retrieval and referrals. Preserve unclassifiable observations. |
| [Analysis](../src/modellens/analysis.py) and [statistics](../src/modellens/stats.py) | Collapse repeats by case, retain per-attempt resources and evaluate paired limits. |
| [Optimisation](../src/modellens/optimize.py) | Enumerate constant and single-condition policies, select with tuning rows only, check held-out evidence and bind versioned components. |
| [Bundles](../src/modellens/bundle.py) and [rendering](../src/modellens/render.py) | Build in a temporary sibling directory and rename on success. Render local HTML, hash files and recompute results on verification. |
| [Monitoring](../src/modellens/monitor.py) | Track labelled windows in supplied order, keeping the first fixed. |
| [CLI](../src/modellens/cli.py) and [action](../action.yml) | Use the same Python decision logic from terminals and CI. The browser filters and explains saved evidence. |

### Identity and trust

The dataset ID covers ordered case content. The contract ID covers suite configuration. The test ID sorts test cases by ID and includes checks, classification and repeats. This lets two historical runs be paired after reordering while rejecting label drift. The run ID covers the full recorded run including observations and creation time. A new execution should have its own ID. These are SHA-256 digests of canonical JSON.

The caller supplies meaningful system revisions. Replay files are hashed, Python file adapters include file content and function name, and chat configuration is fingerprinted without the API key. Python dependencies, external data, tool state or remote model weights can change independently. Preserve an environment lock and record external versions. Policy binding checks component names and revision strings. The application owner remains responsible for their truth.

### Trade-offs

- Python 3.11+ provides TOML support and works in the same process as many ML pipelines. The core requires Pydantic and jsonschema. Model training and browser testing are optional dependencies.
- All observations are kept in memory. Execution scales with cases × systems × attempts. Searching adds roughly policies × tuning observations plus group and classification work. Use representative batches, limit feature cardinality and avoid embedding large or sensitive documents. A self-contained report also loads into browser memory.
- A shallow rule is reviewable and can be bound without a separate serving stack. It cannot optimise arbitrary multi-stage interactions. A full matrix can be expensive and assumes comparable conditions across systems.
- Replay is suitable for CI without credentials. Live code is a trusted extension point. The evaluator does not isolate hostile code, operate a hosted registry, collect continuous telemetry, schedule jobs or deploy changes. See [security boundaries](../SECURITY.md).

## Agent Experiments

[Contracts](../src/modellens/agent/contract.py) describe versioned inputs and observations. A [Git reader](../src/modellens/agent/repository.py) projects exact text blobs. Code comes from the task parent, private checks from the reviewed fix and [guidance](../src/modellens/agent/guidance.py) from an independent pinned revision. The explicit subset keeps solution history and unrelated paths out, at the cost of manual dependency selection.

The structured [runner](../src/modellens/agent/runners.py) takes a closed edit request. A provider gets scoped guidance and code through stdin in an empty directory, with tools disabled. This sacrifices interactive exploration for a measurable input and smaller attack surface. The controller checks guidance hashes, records the request fingerprint, validates additions, changes and deletions, then hands permissible bytes to a [separate grader](../src/modellens/agent/grading.py). Each check starts anew. There is no persistent server, model cache managed by Model Lens, or JavaScript build.

The [scheduler](../src/modellens/agent/execute.py) serialises work with an exclusive journal lock. It reserves each invocation atomically and commits a selection lock before starting confirmation. The [decision layer](../src/modellens/agent/decision.py) builds one complete matrix per phase, running the existing validation and paired assessment for each. Losing systems have no invented confirmation rows. [Storage](../src/modellens/agent/storage.py) seals a separate agent format. Offline verification checks exact file membership, recomputes the lock and verdict, and compares the static report with a fresh render. The original v1 bundle reader remains independent.

[Public API and adapter protocol](agent-experiments.md#python-api-and-other-providers) · [Case study](agent-study.md)

## Native execution

```mermaid
flowchart LR
  G[Local Git objects] --> C[Trusted controller]
  C -->|Task and pinned guidance| P[Codex CLI]
  P <-->|Authorised calls| A[Provider]
  P <-->|stdio MCP via docker exec| D[Networkless development container]
  C -->|Visible seed| D
  D -->|Final text tree| V[Path and content checks]
  V -->|Approved edits| T[Fresh offline grading containers]
  C -->|Protected checks| T
  T --> E[Local evidence and report]
  C -->|Journal and sanitised observations| E
```

The [native adapter](../src/modellens/agent/native.py) keeps authentication with the trusted provider process. A single [terminal tool](../src/modellens/agent/bridge.py) lets the agent explore and iterate. Mounting the host checkout or exposing host shell commands would defeat the clean start. A read-only seed plus a writable container copy keeps mutations out of the source tree. The same controller validates structured and native edit inventories before grading. Custom host runners are unavailable in native mode.

[Exploration](native.md) reuses one complete matrix and computes every baseline comparison. Confirmation retains two independent matrices and one durable selection lock. Both use the same scheduler, token accounting, local exposure ledger and integrity checks. The v2 renderer retains the original v1 template and hashes so old agent reports can still be verified byte for byte.
