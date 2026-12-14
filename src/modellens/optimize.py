"""Exhaustive search over auditable one-condition routes with a separate test decision."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Literal, Self

from pydantic import model_validator

from .analysis import Assessment, Matrix, Outcome, assess, gate, matrix
from .engine import System, test_digest, validate_run
from .models import Name, Objective, Prediction, Record, Request, Run, Suite, Text
from .serde import digest


class Rule(Record):
    primary: Name
    feature: Name | None = None
    equals: Text | None = None
    otherwise: Name | None = None

    @model_validator(mode="after")
    def complete(self) -> Self:
        parts = (self.feature, self.equals, self.otherwise)
        if any(parts) and (not all(parts) or self.otherwise == self.primary):
            raise ValueError("routing rules require a feature, value and two distinct systems")
        return self

    def choose(self, features: Mapping[str, str]) -> str:
        if self.feature is None:
            return self.primary
        if self.feature not in features:
            raise ValueError(f"missing routing feature '{self.feature}'")
        if features[self.feature] == self.equals:
            return self.primary
        assert self.otherwise is not None
        return self.otherwise

    @property
    def label(self) -> str:
        if self.feature is None:
            return self.primary
        return f"{self.feature} = {self.equals} → {self.primary}, else {self.otherwise}"


class Candidate(Record):
    rule: Rule
    rate: float
    value: float | None
    regressions: int
    blocked_by: list[str]


class Search(Record):
    cases: int
    considered: int
    eligible: int
    shortlist: list[Candidate]
    winner: Rule | None


class Policy(Record):
    format_version: Literal[1] = 1
    run_id: str
    status: Literal["keep", "eligible", "blocked"]
    objective: Objective
    rule: Rule
    revisions: dict[Name, Text]

    @model_validator(mode="after")
    def validate_revisions(self) -> Self:
        components = {self.rule.primary, self.rule.otherwise} - {None}
        if components != self.revisions.keys():
            raise ValueError("policy revisions must cover exactly the selected components")
        return self

    def route(
        self, features: Mapping[str, str], *, revisions: Mapping[str, str] | None = None
    ) -> str:
        """Dispatch without model calls. Reject blocked policies and optional revision mismatch."""
        if self.status == "blocked":
            raise ValueError("selected policy failed held-out limits")
        if revisions is not None and any(revisions.get(k) != v for k, v in self.revisions.items()):
            raise ValueError("deployed revisions differ from the evaluated policy")
        return self.rule.choose(features)


class Report(Record):
    format_version: Literal[1] = 1
    run_id: str
    dataset_id: str
    contract_id: str
    test_id: str
    assessments: dict[str, Assessment]
    search: Search | None
    policy: Policy | None
    warnings: list[str]


def bind(policy: Policy, systems: Sequence[System], *, name: str = "routed") -> System:
    """Turn an eligible policy into a callable workflow, including dispatch in wall time."""
    if policy.status == "blocked":
        raise ValueError("cannot bind a blocked policy")
    index = {s.name: s for s in systems}
    if len(index) != len(systems):
        raise ValueError("duplicate component name")
    for key, revision in policy.revisions.items():
        if key not in index or index[key].revision != revision:
            raise ValueError(f"missing component or revision mismatch: {key}")
        if index[key].origin in {"simulation", "replay"}:
            raise ValueError(
                "bind requires executable components. Supply the live implementations."
            )

    def predict(request: Request) -> Prediction:
        selected = policy.route(request.features)
        # Discard any component-only timing. evaluate() measures this entire call.
        return index[selected].predict(request).model_copy(update={"latency_ms": None})

    return System(
        name,
        predict,
        digest(policy)[:16],
        "python",
        f"Bound policy from run {policy.run_id}",
        digest(policy),
    )


def _options(suite: Suite, data: Matrix) -> list[Rule]:
    """Enumerate partitions on tuning features. Avoid mirror duplicates for binary fields."""
    names = sorted(data)
    rules = [Rule(primary=name) for name in names]
    for feature in sorted(suite.route_features):
        counts = Counter(row.case.features[feature] for row in data[suite.baseline])
        values = sorted(counts)
        if len(values) == 2:
            values = values[:1]
        for value in values:
            n = counts[value]
            if min(n, len(data[suite.baseline]) - n) < suite.min_route_cases:
                continue
            rules.extend(
                Rule(feature=feature, equals=value, primary=a, otherwise=b)
                for a in names
                for b in names
                if a != b
            )
    return rules


def apply_rule(rule: Rule, data: Matrix) -> list[Outcome]:
    if rule.feature is None:
        return data[rule.primary]
    return [data[rule.choose(row.case.features)][i] for i, row in enumerate(data[rule.primary])]


def _objective(objective: Objective, summary: Assessment) -> float | None:
    if objective == "quality":
        return summary.metrics.rate
    return summary.metrics.resources[objective]


def search(suite: Suite, data: Matrix) -> Search:
    """This function has no access to test observations."""
    baseline = data[suite.baseline]
    if any(r.case.split != "tune" for rows in data.values() for r in rows):
        raise ValueError("policy search accepts only tuning cases")
    candidates = []
    for rule in _options(suite, data):
        summary = assess(suite, apply_rule(rule, data), baseline)
        blocked = [g.name for g in summary.gates if not g.passed]
        value = _objective(suite.objective, summary)
        if value is None:
            blocked.append("objective_unobserved")
        candidates.append(
            Candidate(
                rule=rule,
                rate=summary.metrics.rate,
                value=value,
                regressions=summary.paired.regressions,
                blocked_by=blocked,
            )
        )

    def rank(c: Candidate) -> tuple[bool, float, float, int, bool, bool, str]:
        value = (
            float("inf")
            if c.value is None
            else c.value * (-1 if suite.objective == "quality" else 1)
        )
        return (
            bool(c.blocked_by),
            value,
            -c.rate,
            c.regressions,
            c.rule.feature is not None,
            c.rule.primary != suite.baseline,
            c.rule.label,
        )

    candidates.sort(key=rank)
    eligible = sum(not c.blocked_by for c in candidates)
    return Search(
        cases=len(baseline),
        considered=len(candidates),
        eligible=eligible,
        shortlist=candidates[:20],
        winner=candidates[0].rule if eligible else None,
    )


def _verify(suite: Suite, result: Assessment, baseline: Assessment, switched: bool) -> Assessment:
    """Separate policy acceptance from exploratory scores for individual systems."""
    checks = list(result.gates)
    if suite.objective != "quality":
        current = _objective(suite.objective, result)
        previous = _objective(suite.objective, baseline)
        # Even a decision to retain the incumbent requires complete objective data.
        change = None if current is None or previous is None else previous - current
        checks.append(gate("objective_savings", change, ">=", 0))
    elif switched and baseline.accepted:
        checks.append(gate("objective_delta", result.paired.delta, ">=", 0))
    return result.model_copy(update={"gates": checks, "accepted": all(c.passed for c in checks)})


def analyze(run: Run) -> Report:
    validate_run(run)
    suite = run.suite
    tuning = matrix(run, "tune")
    selected = search(suite, tuning) if tuning[suite.baseline] else None
    data = matrix(run, "test")
    base = data[suite.baseline]
    summaries = {name: assess(suite, rows, base) for name, rows in data.items()}
    run_id = digest(run)
    policy = None
    warnings = []
    if selected is not None and selected.winner is not None:
        rule = selected.winner
        chosen = apply_rule(rule, data)
        switched = rule.primary != suite.baseline or rule.feature is not None
        verified = _verify(suite, assess(suite, chosen, base), summaries[suite.baseline], switched)
        if rule.feature is not None:
            observed = Counter(row.system for row in chosen)
            counts = [observed[rule.primary], observed[str(rule.otherwise)]]
            branch_gate = gate("smallest_test_branch", min(counts), ">=", 1)
            verified = verified.model_copy(
                update={
                    "gates": [*verified.gates, branch_gate],
                    "accepted": verified.accepted and branch_gate.passed,
                }
            )
        summaries["selected"] = verified
        policy = Policy(
            run_id=run_id,
            objective=suite.objective,
            rule=rule,
            status=("eligible" if switched else "keep") if verified.accepted else "blocked",
            revisions={
                s.name: s.revision for s in run.systems if s.name in (rule.primary, rule.otherwise)
            },
        )
        if not verified.accepted:
            warnings.append("The tuning winner failed verification. No runner-up was substituted.")
        if rule.feature is not None:
            warnings.append(
                "Routing reuses recorded outcomes. Router overhead and interactions require a live test."
            )
    elif selected is not None:
        warnings.append("No tuning policy met every limit with a measured objective.")
    if len({digest(c.input) for c in run.cases}) < len(run.cases):
        warnings.append(
            "Repeated inputs may violate case independence. Interpret intervals with caution."
        )
    if any(s.origin in {"replay", "simulation"} for s in run.systems):
        warnings.append(
            "This run includes imported or simulated observations. Check provenance before comparing timings."
        )
    if any(suite.limits.min_slice_size > s.cases for s in summaries[suite.baseline].slices):
        warnings.append("Some groups are below the configured minimum size for the slice gate.")
    return Report(
        run_id=run_id,
        dataset_id=digest([c.model_dump() for c in run.cases]),
        contract_id=digest(suite),
        test_id=test_digest(run),
        assessments=summaries,
        search=selected,
        policy=policy,
        warnings=warnings,
    )


def target_name(run: Run, report: Report, requested: str | None = None) -> str:
    if requested is not None:
        if requested not in report.assessments:
            raise ValueError(f"unknown or unavailable target '{requested}'")
        return requested
    if report.search is not None:
        if report.policy is None:
            raise ValueError("no eligible tuning policy")
        return "selected"
    others = [s.name for s in run.systems if s.name != run.suite.baseline]
    if len(others) > 1:
        raise ValueError("specify --target for a comparison with multiple alternatives")
    return others[0] if others else run.suite.baseline
