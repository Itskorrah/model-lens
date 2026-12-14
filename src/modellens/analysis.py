"""Aggregate complete paired cases, preserve missingness and enforce release limits."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import fmean
from typing import Literal

from pydantic import Field

from .classification import Confusion, classify
from .models import Case, Limits, Record, Run, Suite, Trial
from .serde import canonical
from .stats import mcnemar, paired_interval, wilson


class Measurements(Record):
    cases: int
    attempts: int
    passed: int
    rate: float
    interval: list[float]
    errors: int
    critical: int
    unstable: int
    varied: int
    resources: dict[str, float | None]
    observed: dict[str, int]
    scores: dict[str, float]
    score_counts: dict[str, int]
    failures: dict[str, int]
    diagnostics: dict[str, int]


class Difference(Record):
    wins: int
    regressions: int
    both_pass: int
    both_fail: int
    delta: float
    interval: list[float]
    p_value: float


class Slice(Record):
    field: str
    value: str | None
    cases: int
    baseline: float
    rate: float
    delta: float
    regressions: int
    wins: int


class Gate(Record):
    name: str
    op: Literal["<=", ">="]
    threshold: float
    actual: float | None
    passed: bool


class Assessment(Record):
    classification: Confusion | None
    metrics: Measurements
    paired: Difference
    slices: list[Slice]
    gates: list[Gate]
    accepted: bool
    insights: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class Outcome:
    case: Case
    system: str
    trials: list[Trial]
    passed: bool
    errors: int
    critical: bool
    unstable: bool
    varied: bool
    resources: list[dict[str, float | None]]


def trial_metrics(trial: Trial, review_usd: float | None) -> dict[str, float | None]:
    p = trial.prediction
    steps = p.steps if p else None
    review = float(p.review) if p and p.review is not None else None
    cost = p.cost_usd if p else None
    operating = None
    if cost is not None and review is not None and review_usd is not None:
        operating = cost + review_usd * review
    return {
        "latency_ms": p.latency_ms if p else None,
        "tokens": p.tokens if p else None,
        "cost_usd": cost,
        "steps": len(steps) if steps is not None else None,
        "retries": sum(step.kind == "retry" for step in steps) if steps is not None else None,
        "delegations": sum(step.kind == "delegate" for step in steps)
        if steps is not None
        else None,
        "step_errors": sum(step.status == "error" for step in steps) if steps is not None else None,
        "denied": sum(step.status == "denied" for step in steps) if steps is not None else None,
        "review_rate": review,
        "operating_usd": operating,
    }


Matrix = dict[str, list[Outcome]]


def matrix(run: Run, split: Literal["test", "tune"]) -> Matrix:
    cases = [case for case in run.cases if case.split == split]
    result: Matrix = {}
    for name, trials in run.trials.items():
        by_id: dict[str, list[Trial]] = defaultdict(list)
        for trial in trials:
            by_id[trial.case_id].append(trial)
        rows = []
        for case in cases:
            attempts = sorted(by_id[case.id], key=lambda t: t.attempt)
            passed = sum(t.passed for t in attempts)
            outputs = {canonical(t.prediction.output) for t in attempts if t.prediction is not None}
            rows.append(
                Outcome(
                    case=case,
                    system=name,
                    trials=attempts,
                    passed=passed == len(attempts),
                    errors=sum(t.error is not None for t in attempts),
                    critical=any(t.critical for t in attempts),
                    unstable=0 < passed < len(attempts),
                    varied=len(outputs) > 1,
                    resources=[trial_metrics(t, run.suite.review_usd) for t in attempts],
                )
            )
        result[name] = rows
    return result


def summarize(rows: Sequence[Outcome]) -> Measurements:
    n = len(rows)
    if not n:
        raise ValueError("cannot summarize an empty split")
    passed = sum(row.passed for row in rows)
    columns: dict[str, list[float]] = {name: [] for name in rows[0].resources[0]}
    scores: dict[str, list[float]] = defaultdict(list)
    failures: Counter[str] = Counter()
    diagnostics: Counter[str] = Counter()
    count = 0
    for row in rows:
        for trial, values in zip(row.trials, row.resources, strict=True):
            count += 1
            for key, value in values.items():
                if value is not None:
                    columns[key].append(value)
            if trial.error is not None:
                failures["execution"] += 1
            if values["retries"]:
                diagnostics["attempts_with_retry"] += 1
                diagnostics["passed_after_retry"] += int(trial.passed)
            retrieval = [f for f in trial.findings if f.kind == "retrieval"]
            if retrieval:
                diagnostics["retrieval_attempts"] += 1
                if not all(f.passed for f in retrieval):
                    diagnostics["retrieval_miss"] += 1
                else:
                    failed = {f.kind for f in trial.findings if not f.passed}
                    output_checks = {"exact", "contains", "absent", "schema", "one_of"}
                    diagnostics["answer_failed_after_hit"] += int(bool(output_checks & failed))
                    diagnostics["citation_failed_after_hit"] += int("citations" in failed)
            for finding in trial.findings:
                if not finding.passed:
                    failures[finding.kind] += 1
                for key, value in finding.metrics.items():
                    scores[key].append(value)
    resources = {
        key: fmean(values) if len(values) == count else None for key, values in columns.items()
    }
    observed = {key: len(values) for key, values in columns.items()}
    latencies = columns["latency_ms"]
    resources["p95_ms"] = (
        sorted(latencies)[math.ceil(count * 0.95) - 1] if len(latencies) == count else None
    )
    observed["p95_ms"] = len(latencies)
    return Measurements(
        cases=n,
        attempts=count,
        passed=passed,
        rate=passed / n,
        interval=list(wilson(passed, n)),
        errors=sum(r.errors for r in rows),
        critical=sum(r.critical for r in rows),
        unstable=sum(r.unstable for r in rows),
        varied=sum(r.varied for r in rows),
        resources=resources,
        observed=observed,
        failures=dict(failures),
        diagnostics=dict(diagnostics),
        scores={k: fmean(v) for k, v in scores.items()},
        score_counts={k: len(v) for k, v in scores.items()},
    )


def difference(rows: Sequence[Outcome], baseline: Sequence[Outcome]) -> Difference:
    n = len(rows)
    winners = losers = both = 0
    for r, b in zip(rows, baseline, strict=True):
        if r.case.id != b.case.id:
            raise ValueError("unpaired case order")
        winners += r.passed and not b.passed
        losers += not r.passed and b.passed
        both += r.passed and b.passed
    return Difference(
        wins=winners,
        regressions=losers,
        both_pass=both,
        both_fail=n - winners - losers - both,
        delta=(winners - losers) / n,
        interval=list(paired_interval(winners, losers, n)),
        p_value=mcnemar(winners, losers),
    )


def slices(rows: Sequence[Outcome], baseline: Sequence[Outcome]) -> list[Slice]:
    fields = sorted({key for r in rows for key in r.case.groups})
    result = []
    for field in fields:
        groups: dict[str | None, list[tuple[bool, bool]]] = defaultdict(list)
        for current, base in zip(rows, baseline, strict=True):
            groups[current.case.groups.get(field)].append((current.passed, base.passed))
        for value, pairs in groups.items():
            n = len(pairs)
            wins = sum(a and not b for a, b in pairs)
            lost = sum(b and not a for a, b in pairs)
            result.append(
                Slice(
                    field=field,
                    value=value,
                    cases=n,
                    rate=sum(a for a, _ in pairs) / n,
                    baseline=sum(b for _, b in pairs) / n,
                    delta=(wins - lost) / n,
                    regressions=lost,
                    wins=wins,
                )
            )
    return sorted(result, key=lambda s: (s.delta, s.rate, s.field, s.value or ""))


def gate(name: str, value: float | None, op: Literal["<=", ">="], threshold: float) -> Gate:
    passed = value is not None and (value <= threshold if op == "<=" else value >= threshold)
    return Gate(name=name, op=op, actual=value, threshold=threshold, passed=passed)


def gates(limits: Limits, m: Measurements, pair: Difference, groups: list[Slice]) -> list[Gate]:
    checks = [
        gate("errors", m.errors, "<=", 0),
        gate("critical", m.critical, "<=", 0),
        gate("cases", m.cases, ">=", limits.min_cases),
        gate("pass_rate", m.rate, ">=", limits.min_pass_rate),
        gate("delta", pair.delta, ">=", -limits.max_drop),
    ]
    if limits.max_regressions is not None:
        checks.append(gate("regressions", pair.regressions, "<=", limits.max_regressions))
    if limits.min_delta_lower is not None:
        checks.append(gate("delta_lower", pair.interval[0], ">=", limits.min_delta_lower))
    if limits.max_slice_drop is not None:
        eligible = [s.delta for s in groups if s.cases >= limits.min_slice_size]
        checks.append(
            gate("worst_slice_delta", min(eligible, default=None), ">=", -limits.max_slice_drop)
        )
    if limits.max_group_gap is not None:
        by_field: dict[str, list[float]] = defaultdict(list)
        for group in groups:
            if group.cases >= limits.min_slice_size:
                by_field[group.field].append(group.rate)
        gaps = [max(rates) - min(rates) for rates in by_field.values() if len(rates) >= 2]
        checks.append(gate("group_gap", max(gaps, default=None), "<=", limits.max_group_gap))
    for key in ("cost_usd", "p95_ms", "steps", "tokens", "review_rate", "operating_usd"):
        limit = getattr(limits, "max_" + key)
        if limit is not None:
            checks.append(gate(key, m.resources[key], "<=", limit))
    return checks


def insights(m: Measurements, pair: Difference, groups: list[Slice], suite: Suite) -> list[str]:
    """Deterministic investigation prompts, deliberately short of causal claims."""
    result = []
    if m.errors:
        result.append(f"Resolve {m.errors} execution errors before interpreting resource averages.")
    if m.critical:
        result.append(f"Inspect {m.critical} cases with critical failures before rollout.")
    if pair.regressions:
        result.append(
            f"Replay the {pair.regressions} regressions even if the net pass rate improved."
        )
    if m.unstable:
        result.append(
            f"Repeat {m.unstable} inconsistent cases with fixed inputs and record sampling settings."
        )
    diagnostic = m.diagnostics
    if diagnostic.get("retrieval_miss"):
        result.append(
            f"Check retrieval ranking first on {diagnostic['retrieval_miss']} attempts that missed the evidence requirement."
        )
    if diagnostic.get("answer_failed_after_hit"):
        result.append(
            f"Output checks failed on {diagnostic['answer_failed_after_hit']} attempts despite passing retrieval. Inspect how the answer uses context."
        )
    if m.failures.get("citations"):
        result.append(
            "Compare each cited span with the retrieved text. A valid quote alone cannot establish entailment."
        )
    if m.failures.get("schema"):
        result.append(
            "Validate the response at the system boundary and test a constrained output format."
        )
    if m.failures.get("review"):
        result.append("Audit human handoffs, including ambiguous cases that bypassed review.")
    if m.failures.get("tools_allowed"):
        result.append("Restrict available actions before execution and recheck denied attempts.")
    if (m.resources["delegations"] or 0) > 0:
        result.append(
            "Try a single-worker variant on simple inputs and measure both steps and pass rate."
        )
    if diagnostic.get("attempts_with_retry"):
        result.append(
            f"{diagnostic['passed_after_retry']} of {diagnostic['attempts_with_retry']} attempts with retries passed. Test a smaller retry budget on matched cases."
        )
    if any(s.delta < 0 and s.cases >= suite.limits.min_slice_size for s in groups):
        result.append(
            "Inspect the largest group declines and check whether affected cases share a failure mode."
        )
    if m.cases < 30 or pair.wins + pair.regressions < 5:
        result.append(
            "Few independent cases or changes. Collect more evidence before generalising the result."
        )
    return result


def assess(suite: Suite, rows: Sequence[Outcome], baseline: Sequence[Outcome]) -> Assessment:
    m = summarize(rows)
    pair = difference(rows, baseline)
    groups = slices(rows, baseline)
    checks = gates(suite.limits, m, pair, groups)
    classification = classify(suite.classification, rows) if suite.classification else None
    if classification is not None and suite.limits.min_macro_f1 is not None:
        checks.append(gate("macro_f1", classification.macro_f1, ">=", suite.limits.min_macro_f1))
    return Assessment(
        classification=classification,
        metrics=m,
        paired=pair,
        slices=groups,
        gates=checks,
        accepted=all(c.passed for c in checks),
        insights=insights(m, pair, groups, suite),
    )
