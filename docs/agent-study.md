# Parcel Desk · which instruction can we remove?

A coding agent receives a short project guide. Could we reduce work by dropping a reminder about returns, or by removing a repeated sentence? This synthetic experiment makes the trade-off observable without an account. [Install from source](agent-experiments.md#install-from-this-source-revision) first.

```sh
model-lens agent demo --open -o lens-runs/agent-demo
model-lens agent demo --positive --ci -o lens-runs/agent-positive
model-lens verify lens-runs/agent-demo
model-lens agent rerun lens-runs/agent-demo --task returns --profile concise -o lens-runs/returns
```

[![Offline verdict and selected regression](images/agent.png)](images/agent.png)

[Phone view](images/agent-mobile.png) · [Generator](../src/modellens/agent/demo.py) · [Reproduce the executable history](reproduction.md#agent-experiments)

## What changed?

Each replay evaluates three profiles on four tuning tasks covering a repair, refactor, test and edge case. Only current and the selected profile reach eight held-out families. The objective is lower simulated cost per attempt, a minimum saving of $0.001, no regressions, no critical failures, at least four cases per phase and at least 75% passing. The longer rewrite loses on tuning cost. Both demonstrations use the same synthetic examples for illustration. Neither provides fresh external evidence about agent behaviour.

| Edit to AGENTS.md | Held-out passes | Simulated saving | Paired change and 95% interval | Decision |
| --- | --- | --- | --- | --- |
| Drop the optional returns reminder | 8 → 7 | 21.0% | −12.5 pp [−57.5, +42.0] | Keep current |
| Drop one repeated preference | 8 → 8 | 20.1% | 0 pp [−42.2, +42.2] | Recommend for this fixture |

Choose **Inspect regression**. In `returns`, the concise edit replaces `abs(units)` with `max(0, units)`. Both discard the sign. The current profile returns `units`, so a return of −3 remains −3. The general checks pass in both cases. The targeted assertion catches the silent break. No amount of simulated saving compensates for that critical loss.

The [replay](../src/modellens/agent/demo.py) derives scripted edits, observations, latency and resource use from fixture text. Its illustrative dollars scale with character count. No code runs in the replay, and no prices or model performance were measured. The second example passes its deliberately lenient teaching policy. Eight correlated examples leave wide uncertainty. For real decisions use stricter limits and fresh, independently sampled families.

## Does independent grading make a difference?

The [executable example](../examples/agent/history.py) creates real parent and fix commits for preserving signed inventory and computing backorder charges. It imports both, protects the unittest harness, and checks the intended failure twice before validating each known fix twice. A scripted runner actually reads the applied guide, edits `parcel.py` and leaves the disposable workspace. The grader applies those edits to a second clean copy and runs both test classes.

Duplicate removal retained both behaviours and reduced simulated work. The one held-out case is intentionally too small for inference. This path exercises Git import, calibration, selection, clean grading, replay, export, application and reversal. The [integration tests](../tests/test_agent.py) also check stale patches, leakage, interrupted calls and repeat use of confirmation data. No commercial agent was queried.
